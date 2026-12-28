"""Every attack of an FF VI mod's ROM against the port's data, judged by the ROM: no game started, about ten seconds.

    python -m romjudge.attacks <the port's folder> --rom <the mod's ROM> [--plugin-data data.json] [--all]

For each of the 256 attacks the port's ability row is read as what it does (snes_spell_effects.row_facts: its functions,
its program, the plugin's rule for it) and written back as a SNES spell record into a scratch copy of the mod's ROM. Then
the same two units fight with the ROM's record and with the port's, on the mod's own battle code: weak and strong, against
defense, against magic defense, against three. Whatever the mod changed for all attacks is on both sides, so nothing here
knows a formula; what is left is what the port made of that one attack. A program of the PR's own stands for vanilla's
routine it came from, so vanilla's ROM answers for it.

  differs    the numbers are not the ROM's: how far off, and where
  unknown    the row runs something with no SNES words and the ROM's attack does damage or healing: nobody compared them.
             Listed because an attack nobody looked at is where a wrong one hides
  remaster   it differs, but as the plain game's remaster differs from the plain game: not the port's doing
"""
import argparse
import csv
import json
import os
import sys
import tempfile
from collections import namedtuple
from dataclasses import replace

sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ff6snes as S  # noqa: E402
import idmap as M  # noqa: E402
import port_spells as PS  # noqa: E402
import prdata as P  # noqa: E402
import snes_spell_effects as E  # noqa: E402
from romjudge.ff6 import PARTY_SIZE, Attack, Game, Unit  # noqa: E402

RECORD = S.SPELLS[1]
IGNORES_DEFENSE, NO_SPLIT, FOES_ONLY = 0x20, 0x40, 0x80   # flags1; FOES_ONLY: never lands on a character
AT_FOES, AT_ALL = 0x40, 0x0C      # the first byte of a record: who is picked, starting with a foe; a whole side at once
PR_IGNORES_DEFENSE, PR_NO_SPLIT = "5", "2"                # content flags (port_flags)
SLACK = 0.02
STEPS = 96000                                             # walked by the party when the attack counts steps

WEAK, STRONG = (dict(level=v, magic=m, vigor=g, stamina=50, hp=4000, max_hp=5000) for v, m, g in ((30, 40, 40), (60, 90, 60)))
TARGET = dict(level=30, hp=3000, max_hp=9000)
# where each attack is tried: (what, caster, target, how many)
POINTS = (("", WEAK, TARGET, 1),
          ("by a strong caster", STRONG, TARGET, 1),
          ("on Defense 128", WEAK, dict(TARGET, defense=128), 1),
          ("on Magic Defense 128", WEAK, dict(TARGET, mdef=128), 1),
          ("on three", WEAK, TARGET, 3))
STURDY = dict(hp=30000, max_hp=40000)                      # a target of several hits: none of them is its last
FAMILIES = (("on a human", True), ("on no human", False))   # when the ROM or the row tells them apart
Verdict = namedtuple("Verdict", "spell ability name what text ratio")


def record(raw, facts, flags):
    """The port's row as a SNES spell record: the ROM's (14 bytes) with everything the numbers come from replaced by the
    row's. Amounts no record can say are `amount`'s."""
    r = bytearray(raw)
    if isinstance(facts.own, int):
        r[9] = facts.own
        return bytes(r)
    heals = facts.does in ("heal", "revive")
    # the PR's healing never looks at defense, but by a rule of the plugin's
    r[2] = r[2] & ~(E.PHYSICAL | IGNORES_DEFENSE | NO_SPLIT) | (IGNORES_DEFENSE if PR_IGNORES_DEFENSE in flags or heals and ("defended", True) not in facts.times else 0) \
        | (NO_SPLIT if PR_NO_SPLIT in flags else 0) | (E.PHYSICAL if "physical" in facts.by else 0)
    r[3] = r[3] & ~E.MP | (E.MP if facts.pool == "mp" else 0)
    r[4] &= ~(E.HEAL | E.DRAIN | E.FRACTION)      # (LEVEL is about who is hit, and one hack made it "never on foes")
    r[9] = PS.NO_EFFECT
    if heals:
        r[4] |= E.HEAL
    if facts.drain:
        r[4] |= E.DRAIN
    kind = facts.by[0] if facts.by else None
    if kind == "share":
        r[4] |= E.FRACTION
    r[6] = min(255, facts.by[1]) if kind in ("share", "power") else 1     # 1: shows whom it lands on
    return bytes(r)


def amount(facts, a, cap):
    """What a row deals whatever the formulas say (a set amount, a level, steps, lost HP), or None."""
    kind = facts.by[0] if facts.by else None
    if kind == "fixed":
        n = facts.by[1]
    elif kind == "level":
        n = a.on.level * facts.by[1] // (a.targets if facts.by[2] else 1)
    elif kind == "steps":
        n = STEPS // facts.by[1]
    elif kind == "missing":
        n = a.by.max_hp - a.by.hp
    else:
        return None
    return min(cap, n)


def factor(facts, a, human):
    """What the plugin's rule does to the number for these units, None when that can't be said here."""
    x = 1.0
    for what in facts.times:
        if what[0] == "part":
            x /= what[1]
        elif what[0] == "humans":
            x *= what[1] if human else 1
        elif what[0] == "equal":
            x *= what[1] if a.by.level == a.on.level else 1
        elif what[0] == "defended":
            continue                          # (in the record)
        elif what[0] == "own_hp":
            stat = a.by.level if what[1] == "level" else min(254, 2 * a.by.stamina)
            x *= stat * (a.by.hp // 256 + 1) // (a.by.max_hp // 256 + 1) / 64
        else:
            return None
    return x


def span(outcome):
    return ("damage", outcome.damage) if outcome.damage else ("heal", outcome.heal) if outcome.heal else (None, None)


def same(x, y):
    return abs(x - y) <= max(2, SLACK * max(x, y))


def cap_of(table):
    """The most one hit does in the port."""
    return next((int(r["value1"]) for r in table("game_constant_int").rows.values() if r["key_name"] == "MAX_HIT_VALUE"), 9999)


def flag_groups(table):
    groups = {}
    for t in (P.Table("content_flag_group"), table("content_flag_group")):
        for r in t.rows.values():
            groups.setdefault(r["group_id"], set()).add(r["content_flag_id"])
    return groups


def points(game, raw, facts):
    """[(what, Attack, whether the target is human)] an attack is tried at. One that never lands on a character is a
    character's, on monsters; a heal that is picked for one's own side is a character's, on another."""
    if raw[4] & E.HEAL and not raw[0] & AT_FOES:
        like = {"states": () if facts.only is None else (facts.only,)}
        alike = {"level": TARGET["level"]} if facts.by and facts.by[0] == "level" else {}     # (the level of one of them, who may be the caster)
        return [(what, Unit(**{**c, **alike}, actor=0), Unit(**{**t, **like}, actor=1), PARTY_SIZE if raw[0] & AT_ALL else n, True)
                for what, c, t, n in POINTS]
    ours = bool(raw[2] & FOES_ONLY) or facts.hits[0] > 1      # (one monster, for every strike to land on)
    by, on = ({"actor": 0}, {}) if ours else ({}, {"actor": 1})
    more = dict(STURDY if facts.hits[0] > 1 and facts.by and facts.by[0] != "share" else {}, states=() if facts.only is None else (facts.only,))
    where = [(what, Unit(**c, **by), Unit(**{**t, **more}, **on), n) for what, c, t, n in POINTS]
    out = [(what, c, t, n, game.is_human(t, n)) for what, c, t, n in where]
    for what, human in FAMILIES:
        t = Unit(**{**TARGET, **more}, monster=game.monster_like(human))
        out.append((what, Unit(**WEAK, actor=0), t, 1, human))
    return [(what, c, t, n, human) for what, c, t, n, human in out]


def compare(rom_path, table, rules=None, spells=None, ability=None, vanilla=True):
    """[Verdict] for each attack: what "same", "differs", "unknown", "remaster" (see above) or "none" (no numbers on either
    side). `table(name)`: the port's table, as prdata's; `rules`: {ability: the plugin's rule for it}; `ability(spell)`: the
    ability the port runs for a spell (the ROM's slot), M.spell unless a mod moved some."""
    rules, ability = rules or {}, ability or M.spell
    rows = table("ability").rows
    tables = E.Tables(table("function_group").rows, table("condition_group").rows)
    van_spells, van_rows = S.spells(S.Rom(P.VANILLA_ROM)), P.Table("ability").rows
    van_tables = E.Tables(P.Table("function_group"), P.Table("condition_group"))
    cores = E.vanilla_cores(van_spells, van_rows, van_tables)
    groups = flag_groups(table)
    game, rom = Game(rom_path), S.Rom(rom_path)
    data = game.data
    todo, scratch, plain = {}, bytearray(data), None
    for s in S.spells(rom):
        k = ability(s.id) if s.id != 255 else None
        at = game.spells + RECORD * s.id
        raw = bytes(data[at:at + RECORD])
        if not k or k not in rows or spells is not None and s.id not in spells or not s.power and s.effect == PS.NO_EFFECT and not any(raw[:4]):
            continue
        facts = E.row_facts(rows[k], tables, rules.get(k), cores)
        mine = record(raw, facts, groups.get(rows[k]["content_flag_group_id"], set()))
        todo[s.id] = (s, k, facts, raw, mine)
        scratch[at:at + RECORD] = mine
    tries = [(i, what, human, Attack(i, c, t, n)) for i in todo for what, c, t, n, human in points(game, todo[i][3], todo[i][2])]
    theirs = game.attacks([a for *_, a in tries], steps_walked=STEPS)
    with tempfile.TemporaryDirectory() as tmp:
        ours = _with_records(tmp, "port.sfc", scratch).attacks([a for *_, a in tries], steps_walked=STEPS)
        native = [i for i, (*_, facts, _, _) in todo.items() if isinstance(facts.own, int)]
        if native:                            # the PR's own programs: vanilla's routines, on vanilla's code
            with open(P.VANILLA_ROM, "rb") as f:
                plain = bytearray(f.read())
            plain = plain[0x200:] if len(plain) % 0x8000 == 0x200 else plain
            for i in native:
                plain[S.SPELLS[0] + RECORD * i:S.SPELLS[0] + RECORD * (i + 1)] = todo[i][4]
            at = [n for n, (i, _, _, a) in enumerate(tries) if i in native and a.on.monster is None]
            asked = _with_records(tmp, "plain.sfc", plain).attacks([tries[n][3] for n in at], steps_walked=STEPS)
            ours = list(ours)
            for n, o in zip(at, asked):
                ours[n] = o
    seen = {}
    for (i, what, human, a), rom_did, port_did in zip(tries, theirs, ours):
        if a.on.monster is None or not isinstance(todo[i][2].own, int):
            seen.setdefault(i, []).append((what, human, a, rom_did, port_did))
    cap = cap_of(table)
    out = [_verdict(s, k, facts, seen[i], rom, cap) for i, (s, k, facts, _, _) in todo.items()]
    return _as_remaster(out, todo, rows, van_rows) if vanilla else out


def _with_records(folder, name, data):
    path = os.path.join(folder, name)
    with open(path, "wb") as f:
        f.write(data)
    return Game(path)


def _deals(raw):
    """What of a spell record its numbers come from: flags, power, hit rate and effect, not the MP it costs."""
    return raw[2:5] + raw[6:10]


def _as_remaster(verdicts, todo, rows, van_rows):
    """The remaster's own differences: an attack whose record and row are the plain game's, and that differs the same way
    there."""
    with open(P.VANILLA_ROM, "rb") as f:
        d = f.read()
    d = d[0x200:] if len(d) % 0x8000 == 0x200 else d
    keep = ("standard_value", "battle_function_group_id", "content_flag_group_id", "process_prog", "data_a", "data_b", "data_c")
    asked = [v.spell for v in verdicts if v.what in ("differs", "unknown") and M.spell(v.spell) in van_rows
             and _deals(d[S.SPELLS[0] + RECORD * v.spell:]) == _deals(todo[v.spell][3])
             and all(rows[v.ability].get(c) == van_rows[M.spell(v.spell)].get(c) for c in keep)]
    if not asked:
        return verdicts
    there = {v.spell: v for v in compare(P.VANILLA_ROM, P.Table, spells=set(asked), vanilla=False)}
    return [v._replace(what="remaster") if v.spell in there and there[v.spell].what == v.what and there[v.spell].text == v.text else v
            for v in verdicts]


def _verdict(s, k, facts, tried, rom, cap):
    name = (S.spell_label(rom, s.id, s.name) or s.name or "").strip() or f"attack {s.id}"
    broken = next((r.error for *_, r, _ in tried if r.error), None)
    if broken:
        return Verdict(s.id, k, name, "unknown", f"the ROM's attack doesn't run: {broken}", None)
    kinds = {span(r)[0] for *_, r, _ in tried} - {None}
    if facts.own is not None and not isinstance(facts.own, int) or facts.by and facts.by[0] == "caster hp" \
            or any(factor(facts, a, human) is None for _, human, a, _, _ in tried):
        if not kinds:
            return Verdict(s.id, k, name, "none", "", None)
        first = span(tried[0][3])
        how = f"the PR's own {facts.own}" if facts.own is not None else f"{facts.by or sorted(facts.times)}"
        return Verdict(s.id, k, name, "unknown", f"the ROM: {first[0] or 'nothing'} {_say(first[1])}, effect ${s.effect:02X}; the row runs {how}", None)
    worst = None
    hits = facts.hits[0] + (len(facts.hits[2]) if len(facts.hits) > 2 else 0) + (facts.pool == "both")     # HP, then MP
    struck = max(r.strikes for *_, r, _ in tried)
    at_once = struck == 1 and hits > 1 and facts.pool != "both"      # one number for all its strikes
    if kinds and struck != hits and not at_once and facts.does and not isinstance(facts.own, int):
        return Verdict(s.id, k, name, "differs", f"the ROM strikes {struck} times, the port {hits}; effect ${s.effect:02X}", hits / struck)
    for what, human, a, rom_did, port_did in tried:
        if at_once and a.on.monster is not None:
            continue                          # (others in that formation take some of them)
        want, have = _numbers(rom_did), _numbers(port_did)      # (of several strikes, the first)
        n = amount(facts, a, cap)
        x = factor(facts, a, human)
        if facts.does == "" and not isinstance(facts.own, int):
            have = [None] * len(have)
        else:
            have = [v and (min(cap, int((n if n is not None else abs(v)) * x)) * (1 if v > 0 else -1) or None) for v in have]
            if at_once and facts.by[0] == "share":       # each takes its share of what is left
                have = [v and round(a.on.hp * (1 - (1 - v / a.on.hp) ** hits)) for v in have]
            elif at_once:
                have = [v and max(-cap, min(cap, v * hits)) for v in have]
        if at_once and a.targets > 1:
            continue
        if any(want) and any(have):           # an effect that takes a chance does nothing on some dice: the others tell
            pairs = [(w, h) for w, h in zip(want, have) if w and h]
            if isinstance(facts.own, int):    # (vanilla's code answered, whose limit is vanilla's)
                pairs = [(w, h) for w, h in pairs if abs(h) < 9999 or cap == 9999]
            if all(w * h > 0 and same(abs(w), abs(h)) for w, h in pairs):
                continue
            ratio = sum(abs(h) for _, h in pairs) / sum(abs(w) for w, _ in pairs)
        elif any(want) or any(have):
            ratio = 0 if any(want) else None
        else:
            continue
        text = f"the ROM: {_did(want)}, the port: {_did(have)}" + (f" ({what})" if what else "")
        far = abs(1 - ratio) if ratio is not None else 9
        if worst is None or far > worst[0] + 0.01:
            worst = (far, ratio, text)
    if worst:
        return Verdict(s.id, k, name, "differs", f"{worst[2]}; effect ${s.effect:02X}", worst[1])
    return Verdict(s.id, k, name, "same" if kinds else "none", "", 1.0 if kinds else None)


def _numbers(outcome):
    """What an attack's first strike did on each die: HP lost, healing below zero, None for nothing."""
    return [d or (-h if h else None) for d, h in outcome.rolls]


def _did(numbers):
    v = [n for n in numbers if n]
    return f"{'damage' if v[0] > 0 else 'heal'} {_say((min(map(abs, v)), max(map(abs, v))))}" if v else "nothing"


def _say(v):
    return "" if not v else str(v[0]) if v[0] == v[1] else f"{v[0]}-{v[1]}"


class Folder:
    """A port folder's tables over the game's (a Magicite CSV holds only the rows the mod changed)."""

    def __init__(self, path):
        self.paths = {}
        for root, _, files in os.walk(path):
            for f in files:
                if f.endswith(".csv") and root.replace("\\", "/").endswith("/Data/Master"):
                    self.paths[f[:-4]] = os.path.join(root, f)

    def __call__(self, name):
        table = P.Table(name)
        if name in self.paths:
            with open(self.paths[name], encoding="utf-8-sig", newline="") as f:
                table.rows.update((int(r["id"]), r) for r in csv.DictReader(f))
        return table


def plugin_data(doc):
    """(the plugin's rules by ability, the ability it runs for each of the ROM's attacks or None) of its data file's contents."""
    ran = (doc.get("snes_ai") or {}).get("attacks")
    return {r["ability_id"]: r for r in doc.get("spell_effects") or []}, (lambda i: ran[i] or M.spell(i)) if ran else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port")
    ap.add_argument("--rom", required=True)
    ap.add_argument("--plugin-data", help="the plugin's data file with its spell_effects")
    ap.add_argument("--all", action="store_true", help="the attacks that are right too")
    a = ap.parse_args(argv)
    rules, ability = {}, None
    if a.plugin_data:
        with open(a.plugin_data, encoding="utf-8") as f:
            rules, ability = plugin_data(json.load(f))
    verdicts = compare(a.rom, Folder(a.port), rules, ability=ability)
    count = {w: sum(v.what == w for v in verdicts) for w in ("same", "differs", "unknown", "remaster", "none")}
    print(f"{len(verdicts)} attacks: {count['same']} deal what the ROM's do, {count['differs']} differ, {count['unknown']} nobody can "
          f"compare from the data, {count['remaster']} differ as the remaster does, {count['none']} deal nothing on both sides")
    for v in sorted(verdicts, key=lambda v: (v.what, -abs(1 - (v.ratio if v.ratio is not None else 9)), v.spell)):
        if v.what in ("differs", "unknown") or a.all:
            times = f"x{v.ratio:.2f} " if v.ratio is not None else ""
            print(f"  {v.what:<8}{v.name:<14} (spell {v.spell:02X}, ability {v.ability}): {times}{v.text}")
    return 1 if count["differs"] else 0


if __name__ == "__main__":
    sys.exit(main())
