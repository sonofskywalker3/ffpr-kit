"""Every attack of an FF V mod's ROM against the port's data, judged by the ROM: no game started, some fifteen seconds.

    python -m romjudge.attacks_ff5 <the port's folder> --rom <the mod's ROM> [--all]

The port's rows are read as the SNES records they stand for (rows_ff5) and written into a scratch copy of the plain game's
ROM. Then the same fights run on both: the mod's ROM with its own records and code, the plain game's with the port's. So a
number the port has otherwise is found, and one that the mod's own code makes and the port has no rule for.

What fights: every weapon (a blow by a weak and a strong fighter, with its criticals and spells coming, from the back row, on
each creature kind and each elemental weakness, thrown, used), every monster (its blow, its spell, a sword and spells on
it), all 256 spells and monsters' attacks both ways, the consumables, the job commands. Compared: what each strike does, the
chance it hits with, what it leaves changed on both sides, and the fighters themselves as the ROM's own start of a battle
makes them of the records (armor is only that).

  differs    a fight ends otherwise, or a fighter starts with other numbers: how far off, and which fields do it
  unknown    the mod changed a field the port's rows have no words for, or one that no fight here shows
  remaster   the remaster itself has another number than the plain game, and neither the mod nor the port touched it
"""
import argparse
import os
import sys
from collections import Counter, namedtuple
from dataclasses import replace

sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ff5snes as F5  # noqa: E402
from romjudge.ff5 import (ALWAYS, AT, FIGHT, ITEM, MAGIC, NOTHING_WORN, THROW, WIDE, Attack, Game, Unit, plain_rom)  # noqa: E402
from romjudge.rows_ff5 import Rows  # noqa: E402

# kind: weapon, armor, monster, spell, item, command; ratio: the port's number over the ROM's, None without numbers;
# why: {field of the record: (the ROM's, the port's)}
Verdict = namedtuple("Verdict", "kind id name what text ratio why")
Entry = namedtuple("Entry", "name rom port unknown touched procs")   # rom, port: a record's fields; touched: the mod or the port changed it

WEAK = dict(level=30, strength=40, agility=35, vitality=30, magic=50)
STRONG = dict(level=60, strength=70, agility=50, vitality=60, magic=80)
TARGET = Unit(level=30, defense=5, mdef=5)
ELEMENTS = ("Fire", "Ice", "Lightning", "Poison", "Holy", "Earth", "Wind", "Water")
KINDS = ("the undead", "toads", "creatures", "avians", "dragons", "heavy ones", "desert ones", "humans")
BROAD_SWORD, SWORD = 0x05, 0x77                                # the plain game's, put on both sides where neither has an item
FIRE, ICE, BOLT, CURE, DEMI = 0x24, 0x25, 0x26, 0x12, 0x3C
SET_COUNTS = {"chicken_knife": 0xA9, "brave_blade": 0xE9}      # LDA #n, SBC #n: for a count of escapes the port sets (F5.ESCAPES)
CONSUMABLES, SPELLS = range(0xE0, 0x100), range(256)
COMMANDS = [c for c in range(0x03, 0x60) if c not in (FIGHT, ITEM, THROW, MAGIC)]
# of a record: what no fight comes from (who may wear it, its picture and words, what it is worth)
ASIDE = {"targeting", "category", "misc", "description", "equip_type", "exp", "gil", "attack_fx", "name_id"}
CAUSES = 4                                                     # named in a text


def fighter(item=NOTHING_WORN[0], states=(), hp=None, body=NOTHING_WORN[3], **numbers):
    return Unit(worn=(item, *NOTHING_WORN[1:3], body, *NOTHING_WORN[4:]), states=states, hp=hp, **numbers)


def weapon_tries(i):
    f = fighter(i, **WEAK)
    out = [("", Attack(f, TARGET, command=FIGHT)),
           ("by a strong fighter", Attack(fighter(i, **STRONG), TARGET, command=FIGHT)),
           (COMES, Attack(f, TARGET, command=FIGHT, percent=ALWAYS)),
           ("after 30 escapes", Attack(f, TARGET, command=FIGHT, escapes=30)),
           ("from the back row", Attack(replace(f, states=("back",)), TARGET, command=FIGHT)),
           ("thrown", Attack(fighter(**WEAK), TARGET, spell=i, command=THROW)),
           ("used", Attack(f, TARGET, command=ITEM))]
    out += [(f"on one weak to {n}", Attack(f, replace(TARGET, weak=1 << b), command=FIGHT)) for b, n in enumerate(ELEMENTS)]
    return out + [(f"on {n}", Attack(f, replace(TARGET, kind=1 << b), command=FIGHT)) for b, n in enumerate(KINDS)]


def monster_tries(i, touched):
    m, f = Unit(monster=i), fighter(SWORD, **WEAK)
    out = [("its blow", Attack(m, fighter(**WEAK), command=FIGHT)), ("a sword on it", Attack(f, m, command=FIGHT))]
    if touched:
        out += [("its Fire", Attack(m, fighter(**WEAK), spell=FIRE)), ("its blow, all chances coming", Attack(m, fighter(**WEAK), command=FIGHT, percent=ALWAYS))]
        out += [(f"{n} on it", Attack(f, m, spell=s)) for n, s in (("Fire", FIRE), ("Ice", ICE), ("Bolt", BOLT), ("Cure", CURE), ("Demi", DEMI))]
    return out


def spell_tries(i):
    f, strong = fighter(**WEAK), fighter(**STRONG)
    return [("", Attack(f, TARGET, spell=i)),
            ("by a strong caster", Attack(strong, TARGET, spell=i)),
            ("on Magic Defense 40", Attack(f, replace(TARGET, mdef=40), spell=i)),
            ("on Defense 40", Attack(f, replace(TARGET, defense=40), spell=i)),
            ("on three", Attack(f, TARGET, spell=i, targets=3)),
            ("on the undead", Attack(f, replace(TARGET, states=("undead",)), spell=i)),
            (COMES, Attack(f, TARGET, spell=i, percent=ALWAYS)),
            ("by a monster", Attack(TARGET, strong, spell=i))]


def item_tries(i):
    f = fighter(**WEAK)
    return [("on a friend", Attack(f, fighter(hp=100, **STRONG), spell=i, command=ITEM)), ("on a monster", Attack(f, TARGET, spell=i, command=ITEM))]


def command_tries(c):
    return [(what, Attack(fighter(SWORD, **how), TARGET, command=c, gil=60000, escapes=30, percent=p))
            for what, how, p in (("", WEAK, 99), ("by a strong fighter", STRONG, 99), (COMES, WEAK, ALWAYS))]


COMES = "with all its chances coming"
TRIES = {"weapon": lambda i, e: weapon_tries(i), "monster": lambda i, e: monster_tries(i, e.touched), "spell": lambda i, e: spell_tries(i),
         "armor": lambda i, e: [], "item": lambda i, e: item_tries(i), "command": lambda i, e: command_tries(i)}
STARTS = {"weapon": lambda i: fighter(i, **WEAK), "armor": lambda i: fighter(body=i, **WEAK), "monster": lambda i: Unit(monster=i)}


# --- what two outcomes have different ---------------------------------------------------------------------------------
def _say(v):
    return str(v[0]) if v[0] == v[1] else f"{v[0]}-{v[1]}"


def _did(o):
    """An outcome in words."""
    if o.error:
        return f"doesn't run ({o.error})"
    said = [f"{w} {_say(o.span(w))}" for w in ("damage", "heal", "mp damage", "mp heal", "own heal", "own loss") if o.span(w)]
    if o.strikes > 1:
        said.append(f"{o.strikes} strikes")
    changed = {k: a for run in o.runs for k, (b, a) in run.changes.items() if k[1] not in ("hp", "mp")}
    said += [f"{'its own ' if who == 'by' else ''}{n} {a:02X}" for (who, n), a in changed.items()]
    return ", ".join(said) or ("a miss" if o.strikes else "nothing")


def _ratio(rom, port):
    for w in ("damage", "heal"):
        a, b = rom.span(w), port.span(w)
        if a and sum(a):
            return round(sum(b or (0, 0)) / sum(a), 4)
    return None


def apart(rom, port):
    """(how far off, ratio, text) of two Outcomes, None when the same happened."""
    if rom.error and port.error:
        return None                          # (a command that needs more than a battle)
    if [(r.strikes, r.changes, r.error) for r in rom.runs] != [(r.strikes, r.changes, r.error) for r in port.runs]:
        ratio = _ratio(rom, port)
        a, b = _did(rom), _did(port)
        if a == b:                           # (the same first strike and changes: what else)
            a, b = (f"{t} then {[s.words for s in o.runs[-1].strikes[1:]]}, {o.runs[-1].changes}" for t, o in ((a, rom), (b, port)))
        return 1 if ratio is None else abs(1 - ratio), ratio, f"the ROM: {a}, the port: {b}"
    if rom.hit != port.hit:
        a, b = ("no roll" if h is None else f"{h[0]}% against {h[1]}%" for h in (rom.hit, port.hit))
        return 0, None, f"the ROM hits with {a}, the port with {b}"
    return None


NAMES = {at: n.replace("_", " ") for n, at in AT.items()} | {AT[n] + 1: n.replace("_", " ") for n in WIDE}
NAMES.update({0x35: "safe from status1", 0x36: "safe from status2", 0x37: "safe from status3", 0x64: "can't evade", 0x66: "safe from commands"})
# a monster's picture of its blow, its experience and gil; the categories of what someone holds, which nothing reads again
QUIET = {0x13, *range(0x67, 0x6B), 0x6C, 0x6D}


def starts_apart(rom, port):
    """{name: (the ROM's, the port's)} of two fighters' bytes at the start of a battle."""
    return {NAMES.get(i, f"byte {i:02X}"): (a, b) for i, (a, b) in enumerate(zip(rom, port)) if a != b and i not in QUIET}


# --- the port's rows and the ROM's records -------------------------------------------------------------------------------
def entries(theirs, plain, rows):
    """({(kind, id): (Entry, table, the port's record)} of all that is a row in the port, {(kind, id): name} of what isn't)"""
    out, missing = {}, {}

    def add(kind, table, i, name, mod, was, fields):
        got = getattr(rows, kind)(i, mod)
        if not got:
            missing[kind, i] = name
        else:
            port = fields(got.record)
            out[kind, i] = (Entry(name, mod, port, tuple(got.unknown), any(d[k] != was[k] for d in (mod, port) for k in was if k in d and k not in ASIDE),
                                  got.procs if got.procs != got.record else None), table, got.record)

    gear = lambda r: dict(zip(F5.ATTACK_INFO, r))            # noqa: E731
    for it, was in zip(theirs.items(), plain.items()):
        if it.kind in ("weapon", "armor"):
            add(it.kind, "weapons", it.id, was.name, it.props, was.props, gear)
    for m, was in zip(theirs.monsters(), plain.monsters()):
        add("monster", "monsters", m.id, was.name, m.props, was.props, lambda r: F5._fields(F5.MONSTER_STATS, r))
    for s, was in zip(theirs.spells(), plain.spells()):
        add("spell", "attacks", s.id, was.name, s.props, was.props, lambda r: dict(zip(F5.MAGIC_INFO, r)))
    return out, missing


def causes(kind, e):
    """{field: (the ROM's, the port's)} where the records differ, in a weapon's own words."""
    a, b = (F5.weapon_fields(p) for p in (e.rom, e.port)) if kind == "weapon" else (e.rom, e.port)
    return {k: (a.get(k), b.get(k)) for k in dict.fromkeys([*a, *b]) if k not in ASIDE and k in a | b and a.get(k) != b.get(k)
            and (kind == "weapon" or k in a and k in b)}


def compare(rom, port, plain=None, only=None):
    """[Verdict] of everything that fights. rom: the mod's ROM, a file or its bytes; port: its audit.model.Port; plain: the plain
    game's bytes; only: {(kind, id)} of what to look at."""
    base = plain or plain_rom()
    vanilla, mod, ours = F5.Game(base), Game(rom, plain=base), Game(base, "the port", plain=base)
    sword, rows = ours.record("weapons", BROAD_SWORD), Rows(port, vanilla)
    theirs = F5.Game(bytes(mod.data), vanilla.rl)
    rows.learn_kinds(theirs.monsters())
    got, missing = entries(theirs, vanilla, rows)
    chances = Game(base, "the port", plain=base)               # (a rod's element and its spell share a byte)
    for (kind, i), (e, table, record) in got.items():
        ours.put(table, i, record)
        chances.put(table, i, e.procs or record)
    at, size = F5.MONSTER_ITEMS                                # and what TARGET has to steal
    for game in (mod, ours, chances):
        game.put("weapons", SWORD, sword)
        game.data[at:at + size] = vanilla.data[at:at + size]
    for game in (ours, chances):                               # the port's rules for the kit's plugin
        for weapon, n in rows.escapes.items():
            at = F5.ESCAPES[weapon][0]
            game.data[at:at + 3] = bytes((SET_COUNTS[weapon], n, 0xEA))
    todo = {k: e for k, (e, *_) in got.items() if only is None or k in only}
    names = {it.id: it.name for it in vanilla.items()}
    for kind, ids in (("item", CONSUMABLES), ("command", COMMANDS)):
        todo.update({(kind, i): Entry(names.get(i) if kind == "item" else f"command {i:02X}", {}, {}, (), False, None) for i in ids
                     if only is None or (kind, i) in only})
    tries = [(k, what, a) for k, e in todo.items() for what, a in TRIES[k[0]](k[1], e)]
    starts = [(k, STARTS[k[0]](k[1])) for k in todo if k[0] in STARTS]
    did = {}
    for name, game in (("rom", mod), ("port", ours)):
        did[name] = game.attacks([a for *_, a in tries]), game.starts([u for _, u in starts])
    again = [n for n, (k, what, a) in enumerate(tries) if todo[k].procs and a.percent == ALWAYS]
    if again:
        for n, o in zip(again, chances.attacks([tries[n][2] for n in again])):
            did["port"][0][n] = o
    seen, sheets = {}, {}
    for (k, what, _), a, b in zip(tries, did["rom"][0], did["port"][0]):
        seen.setdefault(k, []).append((what, a, b))
    for (k, _), a, b in zip(starts, did["rom"][1], did["port"][1]):
        sheets[k] = starts_apart(a, b)
    out = [_verdict(k, e, seen.get(k, []), sheets.get(k, {})) for k, e in todo.items()]
    out += [Verdict(*k, name, "none", "the port has no row for it", None, {}) for k, name in missing.items() if only is None or k in only]
    by = {}
    for kind, i, name, field, snes, pr in rows.remaster():
        by.setdefault((kind, i), (name, []))[1].append(f"{field} {snes} is {pr}")
    return [v if v.what in ("differs", "unknown") or (v.kind, v.id) not in by else
            v._replace(what="remaster", text="the plain remaster's own: " + ", ".join(by[v.kind, v.id][1])) for v in out]


def _verdict(k, e, tried, sheet):
    why = causes(k[0], e)
    worst = None
    for what, a, b in tried:
        d = apart(a, b)
        if d and (worst is None or d[0] > worst[0] + 0.01):
            worst = d[0], d[1], d[2] + (f" ({what})" if what else "")
    if worst is None and sheet:
        worst = 0, None, "in battle: " + _listed(sheet)
    if worst:
        because = _listed(why) or ("the records are the same: the mod's code does it" if not e.unknown else "")
        return Verdict(*k, e.name, "differs", worst[2] + (f"; {because}" if because else ""), worst[1], why)
    left = {**why, **{f: (e.rom.get(f), None) for f in e.unknown}}
    if left:
        return Verdict(*k, e.name, "unknown", "no fight here shows it: " + _listed(left), None, left)
    does = k[0] == "armor" or any(o.strikes or any(r.changes for r in o.runs) for _, a, b in tried for o in (a, b))
    return Verdict(*k, e.name, "same" if does else "none", "", 1.0 if does else None, {})


def _listed(why):
    """A few of {name: (the ROM's, the port's)} in words."""
    said = [f"{n} {'-' if a is None else a} is {'-' if b is None else b}" for n, (a, b) in why.items()]
    return ", ".join(said[:CAUSES]) + (f" and {len(said) - CAUSES} more" if len(said) > CAUSES else "")


def counts(verdicts):
    return Counter(v.what for v in verdicts)


def main(argv=None):
    from audit.model import Port
    from prkit import games
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", help="an audited seed's folder (port/ in it), or the port's own")
    ap.add_argument("--rom", required=True)
    ap.add_argument("--all", action="store_true", help="what is the same, and the remaster's own")
    a = ap.parse_args(argv)
    verdicts = compare(a.rom, Port(a.port, games.get("ff5").vanilla))
    n = counts(verdicts)
    print(f"{len(verdicts)} attacks, weapons and monsters: {n['same']} are the ROM's, {n['differs']} differ, {n['unknown']} nobody can compare "
          f"from the data, {n['remaster']} are the remaster's own, {n['none']} do nothing here")
    for v in sorted(verdicts, key=lambda v: (v.what, v.kind, -abs(1 - v.ratio) if v.ratio is not None else 0, v.id)):
        if v.what in ("differs", "unknown") or a.all:
            print(f"  {v.what:<8}{v.kind} {v.id:02X} {v.name}: {'' if v.ratio is None else f'x{v.ratio:.2f} '}{v.text}")
    return 1 if n["differs"] else 0


if __name__ == "__main__":
    sys.exit(main())
