"""A damage log of real play, judged by the ROM: every number the port dealt or healed, against the numbers the original
game's own code can give for the same two units.

    python -m romjudge.log <log.csv> --rom <the mod's ROM> [--since 2026-12-27] [--all]

The log is the kit's battle ledger, which every mod on the kit keeps (in each bug report; BepInEx/battle_ledger.csv with
BattleLedgerCsv on), or a mod's own damage log with the same columns as DAMAGE_LOG: a line per hit with both units'
stats. What it doesn't say (Shell, Defend, Morph, an Earring, an element at half) is tried: a number that some state
explains is right. What no state explains is listed by attack, with how far off it is. An attack whose numbers are all off
by the same factor is a rule the port has wrong, whatever the reason.
"""
import argparse
import collections
import csv
import os
import statistics
import sys
from dataclasses import replace

sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ff6snes as S  # noqa: E402
import idmap as M  # noqa: E402
from romjudge.ff6 import Attack, Game, Unit  # noqa: E402

NAMES = ["Terra", "Locke", "Cyan", "Shadow", "Edgar", "Sabin", "Celes", "Strago", "Relm", "Setzer", "Mog", "Gau", "Gogo", "Umaro"]
SLACK = 0.02                                 # the dice tried are five of 256, and the port rounds in its own places
HITS = {"Hit", "Critical", "Recovery"}
DAMAGE_LOG = ("time", "kind", "ability", "atk", "atk_side", "atk_lv", "atk_vigor", "atk_magic", "atk_spirit", "tgt", "tgt_side", "tgt_lv",
              "tgt_def", "tgt_mdef", "tgt_spirit", "value", "hit")    # (what is read of it)


def rows(path, since=None):
    """The log's hits, each with its session and how many units its attack was aimed at ("aimed")."""
    out, session, header = [], "", None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("# session"):
                session = line[10:].strip()
            elif line.startswith("time,"):
                header = line.strip().split(",")
            elif header and (not since or session[:len(since)] >= since):
                r = dict(zip(header, next(csv.reader([line.strip()]))))
                r["session"] = session
                out.append(r)
            elif line.startswith("seq,") and "atk_stats" in line:
                f.seek(0)
                out = list(filter(None, map(ledger_row, csv.DictReader(f))))
                out = [r for r in out if not since or r["session"][:len(since)] >= since]
                break
    cast = []
    for r in out + [None]:
        same = cast and r and all(r[k] == cast[0][k] for k in ("session", "time", "kind", "ability", "atk"))
        if cast and (not same or any(r["tgt"] == c["tgt"] and r["tgt_side"] == "P" for c in cast)):
            for c in cast:
                c["aimed"] = len(cast)
            cast = []
        if r:
            cast.append(r)
    return out


def unapplied(path, since=None):
    """The ledger's hits whose number isn't what the target's HP lost: {(attacker's side, ability): [(hits like that, hits),
    an example]}. The game keeps the number it shows and the result it takes from HP apart, so a plugin can change one
    of them only. An act's hits on one target share its HP before and after, so they count together."""
    acts = collections.OrderedDict()
    with open(path, encoding="utf-8", errors="replace") as f:
        if not f.readline().startswith("seq,"):
            return {}                          # a mod's own damage log: no HP in it
        f.seek(0)
        for e in csv.DictReader(f):
            if e.get("src", "function") != "function":   # a number seen on screen only (poison), put down to the act under way
                continue
            if e["kind"] != "hit" or e["value_kind"] != "hp" or not e["value"] or not e["ability"] or e["result"] == "miss" or \
                    not e["tgt_hp_before"] or not e["tgt_hp_after"] or since and e["time"][:len(since)] < since:
                continue
            key = tuple(e[k] for k in ("atk_side", "atk", "ability", "tgt_side", "tgt", "tgt_slot", "tgt_hp_before", "tgt_hp_after"))
            acts.setdefault((*key, e["time"][:16]), []).append(e)
    out = {}
    for hits in acts.values():
        e = hits[0]
        before, after, most = int(e["tgt_hp_before"]), int(e["tgt_hp_after"]), int(e["tgt_hp_max"] or 0)
        shown = sum(-abs(int(h["value"])) if h["result"] == "heal" else abs(int(h["value"])) for h in hits)
        if after <= 0 or most and after >= most:         # down, or full again: the rest of the number had nothing to take
            continue
        count, example = out.setdefault((e["atk_side"], e["ability"]), ([0, 0], []))
        count[1] += 1
        if abs(before - after - shown) > 1:
            count[0] += 1
            example.append(f"{shown} shown on {e['tgt']}, whose HP went from {before} to {after}")
    return {k: (tuple(count), example[0]) for k, (count, example) in out.items() if example}


def ledger_row(e):
    """A hit of the kit's battle ledger as a damage log's row, or None."""
    if e["kind"] != "hit" or not e["ability"] or not e["value"] or e["value_kind"] != "hp" or not e["atk_stats"] or not e["tgt_stats"]:
        return None
    by, on = ({k: v for k, _, v in (x.partition("=") for x in e[c].split())} for c in ("atk_stats", "tgt_stats"))
    heal = e["result"] == "heal"
    name = lambda s: f"monster {e[s + '_id']}" if e[s + "_side"] == "E" else e[s]  # noqa: E731
    return {"session": e["time"][:10], "time": e["time"][11:19], "kind": "heal" if heal else "magic", "ability": e["ability"],
            "atk": name("atk"), "atk_side": e["atk_side"], "atk_lv": by["lv"], "atk_vigor": by["vigor"], "atk_magic": by["magic"],
            "atk_spirit": by["stamina"], "tgt": name("tgt"), "tgt_side": e["tgt_side"], "tgt_lv": on["lv"], "tgt_def": on["defense"],
            "tgt_mdef": on["mdef"], "tgt_spirit": on["stamina"], "value": str(abs(int(e["value"]))),
            "hit": {"heal": "Recovery", "crit": "Critical", "hit": "Hit"}.get(e["result"], "Miss")}


def attack(r, spells, monsters):
    """The row as an Attack of the ROM's, or None: no attack of the ROM's 256 (an item, a command)."""
    spell = spells.get(int(r["ability"]))
    if spell is None or r["kind"] not in ("magic", "heal"):
        return None
    n = lambda k: int(float(r[k] or 0))
    who = lambda k: NAMES.index(r[k]) if r[k] in NAMES else 0
    by = Unit(level=n("atk_lv"), vigor=n("atk_vigor"), magic=n("atk_magic"), stamina=n("atk_spirit"),
              actor=who("atk") if r["atk_side"] == "P" else None)
    beast = r["tgt"].split()[-1] if r["tgt"].startswith("monster ") else None
    on = Unit(level=n("tgt_lv"), stamina=n("tgt_spirit"), defense=min(255, n("tgt_def")), mdef=min(255, n("tgt_mdef")),
              actor=who("tgt") if r["tgt_side"] == "P" else None, monster=monsters.get(int(beast)) if beast else None)
    if by.actor is not None and on.actor is not None and by.actor == on.actor:
        on = replace(on, actor=1 if by.actor == 0 else 0)
    return Attack(spell, by, on, targets=min(4, r["aimed"]))


def states(a, elements):
    """The states the log doesn't name that could be on, as attacks: [(what, attack)], the plain one first."""
    out = [("", a)]
    party = a.on.actor is not None
    shapes = [("Shell", (), ("shell",))]
    if party:
        shapes += [("Defend", (), ("defend",)), ("Shell and Defend", (), ("shell", "defend"))]
    if a.by.actor is not None:
        shapes += [("an Earring", ("earring",), ()), ("an Earring on Shell", ("earring",), ("shell",))]
        if a.by.actor == 0:
            shapes += [("Morph", ("morph",), ()), ("Morph and an Earring", ("morph", "earring"), ()), ("Morph on Shell", ("morph",), ("shell",))]
    if party:
        shapes += [("a morphed target", (), ("morph",))] if a.on.actor == 0 else []
    for what, by, on in shapes:
        out.append((what, replace(a, by=replace(a.by, states=by), on=replace(a.on, states=on))))
    if party and elements:
        for what, change in (("half to its element", {"half": 0xFF}), ("weak to its element", {"weak": 0xFF})):
            out += [((f"{w}, {what}" if w else what), replace(v, on=replace(v.on, **change))) for w, v in list(out[:3])]
    if a.targets > 1:
        out += [((f"{w}, one target" if w else "one target"), replace(v, targets=1)) for w, v in list(out)]
    return out


def fits(value, span):
    return span is not None and span[0] * (1 - SLACK) - 1 <= value <= span[1] * (1 + SLACK) + 1


def moved(text):
    """"131:6131,138:" -> {131: 6131, 138: None}: a porter profile's spell_relocations, for the command line"""
    return {int(k): int(v) if v else None for k, _, v in (x.partition(":") for x in (text or "").split(",") if x.strip())}


def judge(game, log, relocations=None):
    """[(row, attack, plain Outcome, what explains the number: a state, "" the plain attack, None nothing)]
    relocations: the mod's attacks whose ability isn't the kit's usual one ({SNES id: ability}, None: it has none)"""
    ability = {**{i: M.spell(i) for i in range(255)}, **(relocations or {})}
    spells = {ability[i]: i for i in range(254, -1, -1) if ability[i] is not None}
    monsters = {M.monster(e): e for e in range(384) if M.monster(e) is not None}
    records = {s.id: s for s in S.spells(S.Rom(game.path))}
    asked, about = {}, []
    for r in log:
        if r["hit"] not in HITS:
            continue
        a = attack(r, spells, monsters)
        if a:
            tries = states(a, records[a.spell].elements)
            about.append((r, a, tries))
            for _, v in tries:
                asked.setdefault(v, None)
    todo = list(asked)
    for a, o in zip(todo, game.attacks(todo)):
        asked[a] = o
    out = []
    for r, a, tries in about:
        value, healed = int(float(r["value"])), r["kind"] == "heal"
        if value < 0:                         # an element the target absorbs: the log writes it below zero
            value, healed = -value, not healed
        side = lambda o: o.heal if healed else o.damage
        why = next((what for what, v in tries if fits(value, side(asked[v]))), None)
        out.append((r, a, asked[a], why))
    return out


def ratio(row, attack, plain):
    """How far the number is from the middle of the ROM's plain ones, None when the ROM's attack does nothing."""
    span = plain.heal if row["kind"] == "heal" else plain.damage
    return int(float(row["value"])) / ((span[0] + span[1]) / 2) if span and span[1] else None


def gear(judged):
    """What a character wears is not in the log: a factor that several different attacks of one character share in one
    session is their gear's (or an esper's), not an attack's. Those hits are explained by it."""
    who = collections.defaultdict(list)
    for i, (r, a, plain, why) in enumerate(judged):
        x = ratio(r, a, plain)
        if why is None and a.by.actor is not None and x and x > 0:
            who[(r["session"], r["atk"], r["kind"])].append((i, a.spell, x))
    out = list(judged)
    for hits in who.values():
        for i, spell, x in hits:
            if len({s for _, s, y in hits if s != spell and abs(y / x - 1) < 0.08}) >= 2:
                r, a, plain, _ = out[i]
                out[i] = (r, a, plain, "what they wear")
    return out


def report(judged, name, everything=False):
    """The attacks with numbers nothing explains, worst first: [lines]."""
    groups = collections.defaultdict(list)
    for r, a, plain, why in judged:
        groups[(a.spell, "the party" if a.by.actor is not None else "monsters", r["kind"])].append((r, a, plain, why))
    lines = []
    for (spell, side, kind), hits in groups.items():
        off = [h for h in hits if h[3] is None]
        if not off and not everything:
            continue
        ratios = [x for x in (ratio(*h[:3]) for h in off) if x is not None]
        r, a, plain, _ = off[0] if off else hits[0]
        span = plain.heal if kind == "heal" else plain.damage
        times = (f"off, x{statistics.median(ratios):.2f} ({min(ratios):.2f}-{max(ratios):.2f})" if ratios else
                 "off, the ROM does nothing" if off else "off")
        who = ", ".join(sorted({h[0]["atk"] for h in off})) if side == "the party" else side
        lines.append((-len(off) / len(hits), -len(off), f"{name(spell):<16} by {who:<28} {kind:<5} {len(off):>4} of {len(hits):<4} {times}; "
                      f"e.g. {r['value']} on {r['tgt']} where the ROM gives {f'{span[0]}-{span[1]}' if span else 'none'}"))
    return [text for _, _, text in sorted(lines)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log")
    ap.add_argument("--rom", required=True)
    ap.add_argument("--since", help="sessions from this day on (2026-12-27)")
    ap.add_argument("--moved", type=moved, metavar="ID:ABILITY,...",
                    help="attacks the mod's port gives an ability of their own (131:6131,138: for none)")
    ap.add_argument("--all", action="store_true", help="the attacks with nothing wrong too")
    a = ap.parse_args(argv)
    game = Game(a.rom)
    log = rows(a.log, a.since)
    judged = gear(judge(game, log, a.moved))
    names = {s.id: (s.name or "").strip() or str(s.id) for s in S.spells(S.Rom(a.rom))}
    off = sum(1 for *_, why in judged if why is None)
    print(f"{len(log)} hits in the log, {len(judged)} by the ROM's own attacks: {len(judged) - off} as the ROM gives, {off} not")
    for line in report(judged, lambda i: names.get(i, str(i)), a.all):
        print("  " + line)
    wrong = unapplied(a.log, a.since)
    if wrong:
        print("numbers that aren't what the HP lost (many of an attack's: its rule changes only one of the two; a few: poison or a counter in between):")
    for (side, ability), ((n, of), example) in sorted(wrong.items(), key=lambda x: -x[1][0][0] / x[1][0][1]):
        print(f"  ability {ability:<5} by {'the party' if side == 'P' else 'monsters':<10} {n} of {of}; e.g. {example}")
    return 1 if off or any(2 * n >= of for (n, of), _ in wrong.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
