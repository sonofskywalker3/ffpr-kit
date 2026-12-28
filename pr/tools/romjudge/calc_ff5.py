"""The remaster's battle arithmetic against the ROM's, question by question: FF V (docs/ff5-battle-rules.md).

    python -m romjudge.calc_ff5 batch PORT --rom ROM --dll DLL OUT.json     (from tools/)
    python -m romjudge.calc_ff5 read LOG --rom ROM [--all] [--save FILE]

batch  a run for the workshop's runner: a party of the port's weapons before a few of its monsters, and the harness's `calc`
       (Ff5/HarnessCalc.cs) asking the game what every spell, every kind of weapon and a few states would do, many times each.
read   that run's log: the ROM is asked the same with the same fighters, and what isn't alike is listed, by attack type.
"""
import argparse
import collections
import dataclasses
import functools
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ff5_ai  # noqa: E402
import ff5_ai_batch as BATCH  # noqa: E402
import ff5_idmap as M5  # noqa: E402
from audit.walker import REQFILE  # noqa: E402
import ff5snes as F5  # noqa: E402
from romjudge import ff5 as ROM  # noqa: E402

TIMES = 48
# the conditions put on both fighters, two in each battle
STATES = (410, 19, 412, 401, 402, 9, 34, 14)          # Berserk, Protect, Shell, Mini, Toad, Blind, Zombie, Image
CREATURES = {"undead": 0x01, "toad": 0x02, "creature": 0x04, "avian": 0x08, "dragon": 0x10, "heavy": 0x20, "desert": 0x40, "human": 0x80}


def load(rom):
    with open(rom, "rb") as f:
        return F5.Game(f.read())


def weapons(game, idm, extra=()):
    """[SNES weapon]: one of every attack type somebody can hold (the plainest), then `extra`"""
    by = {}
    for it in game.items():
        if it.kind == "weapon" and idm.item(it.id) and it.props["atk_type"] and it.props["equip_type"] is not None:
            key = it.props["atk_type"]
            if key not in by or 0 < it.props["power"] < 120 and by[key].props["power"] == 0:
                by[key] = it
    return [by[k].id for k in sorted(by)] + [x for x in extra]


def places(game, dialect):
    """[(PR party, SNES monster, why)] for a first monster that is plain, undead, heavy, weak and proof against elements"""
    mons = {m.id: m.props for m in game.monsters()}
    single = {}
    for p, (members, shown) in dialect["formations"].items():
        first = next((m for k, m in enumerate(members) if m >= 0 and shown >> (7 - k) & 1), None)
        if first is not None and len({m for m in members if m >= 0}) == 1 and first < 256:
            single.setdefault(first, int(p))
    wants = [("plain", lambda m: not m["creature_type"] and not m["element_weak"] and not m["element_absorb"] and not m["element_immune"] and m["defense"] >= 5 and m["mdefense"] >= 5 and m["evade"] >= 5),
             ("undead", lambda m: m["creature_type"] & 0x01 and m["defense"] >= 5),
             ("heavy", lambda m: m["creature_type"] & 0x20 and m["mdefense"] >= 5),
             ("weak", lambda m: m["element_weak"] and m["element_absorb"] and not m["creature_type"] & 0x21),
             ("a magician", lambda m: m["magic"] >= 10 and m["mevade"] >= 10 and not m["creature_type"] & 0x21)]
    out = []
    for why, ok in wants:
        m = max((m for m in single if ok(mons[m]) and mons[m]["hp"] < 30000), key=lambda m: (min(mons[m]["level"], 40), mons[m]["hp"]), default=None)
        if m is not None:
            out.append((single[m], m, why))
    return out


def batch(port, rom, dll, name="cd-calc"):
    game, idm = load(rom), M5.load()
    with open(os.path.join(port, "snes_ai.json"), encoding="utf-8") as f:
        dialect = json.load(f)["dialect"]
    abilities = sorted(set(idm.spells.values()) if hasattr(idm, "spells") else {int(v) for v in json.load(open(os.path.join(M5.HERE, "..", "data", "ff5_idmap.json"), encoding="utf-8"))["spells"].values()})
    content = {v: k for k, v in content_of(idm).items()}
    held, spots = weapons(game, idm), places(game, dialect)
    print("weapons", held, "\nplaces", spots, "\nabilities", len(abilities))
    chunks = [abilities[i:i + 40] for i in range(0, len(abilities), 40)]
    say = lambda c: ",".join(map(str, c))  # noqa: E731
    start = [*BATCH.START[:12], "fixture level party 45", *BATCH.START[13:16], "combat pr"]
    asks = [{"id": "start", "from": "the port's New Game", "steps": start, "keep_going": False, "pass": ["combat"], "fail": BATCH.FAIL}]
    begin = lambda p: [f"battle {p}", "until battle phase Play 60", "calc units"]  # noqa: E731
    fours = [held[i:i + 4] for i in range(0, len(held), 4)]
    for n, four in enumerate(fours):
        p, _m, why = spots[0]
        steps = [f"equip c{i + 1} {content[w]} 1" for i, w in enumerate(four)] + ["fixture heal", *begin(p)]
        steps += [f"calc p{i} e0 {TIMES} r" for i in range(len(four))] + [f"calc p0 p1 {TIMES} r", f"calc e0 p0 {TIMES} 381"]
        if n == 0:
            steps += ["calc log on", "act p0 1 0 e0 turn", "sleep 4", "act e0 1 381 p0 turn", "sleep 4", "calc log off"]
        for s in STATES[n * 2:n * 2 + 2]:
            for who in ("p0", "e0"):
                steps += [f"cond {who} +{s}", "sleep 0.5", "calc units", *(f"calc p{i} e0 {TIMES} r" for i in range(len(four))), f"calc e0 p0 {TIMES} 381", f"cond {who} -{s}"]
        asks.append({"id": f"blows{n}", "from": f"weapons {four} on {why}", "steps": [*steps, "endfight", *BATCH.BACK], "pass": [r"calc: \d+ asked, 0 failed"],
                     "fail": BATCH.FAIL, "keep_going": True})
    for n, (p, m, why) in enumerate(spots):
        steps = ["fixture heal", *begin(p)]
        for c in chunks:
            steps += [f"calc p0 e0 {TIMES} {say(c)}", *([f"calc p0 p1 {TIMES} {say(c)}", f"calc e0 p0 {TIMES} {say(c)}", f"calc p0 e0 {TIMES} {say(c)} 3"] if n == 0 else [])]
        steps += [f"calc p{i} e0 {TIMES} r" for i in range(4)] if n else []
        asks.append({"id": f"spells{n}", "from": f"every spell on monster {m}: {why}", "steps": [*steps, "endfight", *BATCH.BACK], "pass": [r"calc: \d+ asked, 0 failed"],
                     "fail": BATCH.FAIL, "keep_going": True})
    port = os.path.abspath(port).replace("\\", "/")
    run = {"name": name, "kind": "kit", "game": "ff5", "graphics": False, "reuse": False, "minutes": 30, "reqfile": REQFILE,
           "setup": [["python", "tools/ff5_port_check.py", "setup", port, os.path.abspath(dll).replace("\\", "/")]],
           "undo": [["python", "tools/ff5_port_check.py", "undo", port]], "requests": asks}
    return {"name": name, "mod": "none", "about": "the remaster's battle arithmetic asked directly, for the ROM judge", "runs": [run]}


def content_of(_idm=None):
    """{PR content id: SNES item}"""
    with open(os.path.join(os.path.dirname(os.path.abspath(M5.__file__)), "..", "data", "ff5_idmap.json"), encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for snes, (kind, row) in d["items"].items():
        c = d["content"].get(f"{kind}:{row}")
        if c:
            out[int(c)] = int(snes)
    return out


def questions(path):
    """[(the fighters as they stood, question)] of a log"""
    units, out = {}, []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            at = line.find("[calc] {")
            if at < 0:
                continue
            q = json.loads(line[at + 7:])
            if "unit" in q:
                units = {**units, q["unit"]: q}
            elif "got" in q:
                out.append((units, q))
    return out


# --- the ROM's side ------------------------------------------------------------------------------------------------------
MISS, ZERO = 2, 3
WORD = {0: "damage", 1: "damage", 4: "heal", 5: "mp damage", 6: "mp heal", 7: "mp damage", 8: "damage", 9: "mp damage"}      # HitType -> run's word
PARTY_EXACT = {"level": "level", "hp": "hp", "max_hp": "max_hp", "mp": "mp", "strength": "strength", "agility": "agility", "vitality": "vitality", "magic": "magic",
               "defense": "defense", "evade": "evade", "mdef": "mdef", "mevade": "mevade"}
MONSTER_EXACT = {k: v for k, v in PARTY_EXACT.items() if k not in ("strength", "agility", "vitality")} | {"attack": "attack"}
NOT_HELD = 0x80


def status_bytes(conditions):
    """{name of AT: byte} of the PR's conditions"""
    out = collections.Counter()
    for bit, c in ff5_ai.STATUS.items():
        if bit[1:2] == "." and c in conditions and bit != "1.0":         # (two images: the second bit)
            out[f"status{int(bit[0]) + 1}"] |= 1 << int(bit[2])
    return dict(out)


def rom_unit(u, idm, content):
    """The judge's Unit of a `calc units` line."""
    exact = {n: min(u[k], 0xFFFF if n in ROM.WIDE else 0xFF) for k, n in (PARTY_EXACT if u["unit"][0] == "p" else MONSTER_EXACT).items() if k in u}
    states = {**dict.fromkeys(("status1", "status2", "status3"), 0), **status_bytes(u["conditions"])}
    exact.update(states)
    if u["unit"][0] == "e":
        return ROM.Unit(monster=MONSTERS(idm)[u["id"]], exact=tuple(exact.items()))
    held = {int(slot): content.get(c, 0) for slot, c in u["worn"].items()}
    hands = [held.get(1), held.get(2)]
    shield = next((h for h in hands if h and h > NOT_HELD), NOT_HELD)              # (what is armor in a hand)
    right, left = (NOT_HELD if not h or h > NOT_HELD else h for h in hands)
    if right == left == NOT_HELD:
        right = ROM.FISTS
    return ROM.Unit(level=u["level"], worn=(right, left, *(held.get(k, NOT_HELD) for k in (3, 4, 5)), shield), states=("back",) if u["back"] else (),
                    exact=tuple(exact.items()))


@functools.lru_cache(None)
def MONSTERS(_idm):
    out = {}
    for snes in range(384):
        out.setdefault(_idm.monster(snes), snes)
    return out


def said(answer):
    """(HitType, number, the conditions, the rest) of one of the harness's answers"""
    m = re.match(r"(\d+):(-?\d+)(.*?)((?: \+\d+(?:\+\d+)*)?)$", answer)
    return (int(m[1]), int(m[2]), tuple(int(x) for x in m[4].split("+")[1:]), m[3].strip()) if m else (None, 0, (), answer)


def compare(path, rom):
    """[(units, question, attack, Outcome without the chances, with them)] of a log against a ROM"""
    game, idm, content = ROM.Game(rom), M5.load(), content_of()
    spell_of = {}
    for s in range(256):
        spell_of.setdefault(idm.spell(s), s)
    asked, attacks = [], []
    for units, q in questions(path):
        what = q["what"]
        by, on = (rom_unit(units[q[k]], idm, content) for k in ("by", "on"))
        if what == "l":
            continue
        if what == "r" or int(what) == 381:
            a = ROM.Attack(by, on, command=ROM.FIGHT)
        elif int(what) in spell_of:
            a = ROM.Attack(by, on, spell=spell_of[int(what)], targets=min(q["sum"], 3))
        else:
            continue
        asked.append((units, q))
        attacks += [a, dataclasses.replace(a, percent=ROM.ALWAYS)]
    got = game.attacks(attacks)
    return [(u, q, attacks[2 * i], got[2 * i], got[2 * i + 1]) for i, (u, q) in enumerate(asked)]


def hit_chance(o):
    """Of the ROM: the chance to hit less the chance to evade, None when it rolls none"""
    if not o.hit:
        return None
    to_hit, evade = o.hit
    return min(to_hit, 100) / 100 * (1 - min(evade, 99) / 100)


def differences(units, q, a, never, always):
    """[(what, text)] where an answer of the game's isn't what the ROM does"""
    got = [(*said(k), n) for k, n in q["got"].items()]
    times, out = sum(n for *_x, n in got), []
    if any(h is None for h, *_x in got):
        return [("error", str(q["got"]))]
    if never.error:
        return [("the ROM", never.error)]
    hits = sum(n for h, *_x, n in got if h != MISS)
    p = hit_chance(never)
    miss = all(s.missed or not s.words for r in never.runs for s in r.strikes) and not any(k[1] not in ("mp",) for r in never.runs for k in r.changes)
    want = 0 if miss else 1 if p is None else p
    if abs(hits / times - want) > 0.05 + 2.6 * math.sqrt(max(want * (1 - want), 0.01) / times):
        out.append(("hits", f"{hits / times:.2f} of the time, the ROM {want:.2f}"))
    spans = collections.defaultdict(list)
    for h, v, _c, _r, _n in got:
        if h not in (MISS, ZERO) and h in WORD:
            spans[WORD[h]].append(v)
    if hits and want:
        for word in ("damage", "heal", "mp damage", "mp heal"):
            rom = [s for s in (never.span(word), always.span(word)) if s]
            lo, hi = (min(s[0] for s in rom), max(s[1] for s in rom)) if rom else (0, 0)
            lo, hi = min(lo, 9999), min(hi, 9999)
            mine = [v for v in spans.get(word, ()) if v]
            if not mine and hi:
                out.append((word, f"none, the ROM {lo}-{hi}"))
            elif mine and (min(mine) < lo or max(mine) > hi):
                out.append((word, f"{min(mine)}-{max(mine)}, the ROM {lo}-{hi}"))
            elif mine and hits >= 30 and hi > lo and (max(mine) - min(mine)) < 0.6 * (hi - lo):
                out.append((word, f"only {min(mine)}-{max(mine)}, the ROM {lo}-{hi}"))
        mine = {c for *_x, cs, _r, _n in got for c in cs}
        rom = set()
        for r in never.runs + always.runs:
            for (who, name), (before, after) in r.changes.items():
                if who == "on" and name.startswith("status"):
                    rom |= {ff5_ai.STATUS.get(f"{int(name[-1]) - 1}.{b}", f"{name[-1]}.{b}") for b in range(8) if after & ~before & 1 << b}
        if mine != rom:
            out.append(("status", f"{sorted(mine)}, the ROM {sorted(rom, key=str)}"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="romjudge.calc_ff5", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("batch")
    b.add_argument("port"); b.add_argument("out"); b.add_argument("--rom", required=True); b.add_argument("--dll", required=True)
    r = sub.add_parser("read")
    r.add_argument("log"); r.add_argument("--rom", required=True); r.add_argument("--all", action="store_true"); r.add_argument("--save")
    a = ap.parse_args(argv)
    if a.cmd == "batch":
        doc = batch(a.port, a.rom, a.dll)
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(doc, f, indent=1)
        for q in doc["runs"][0]["requests"]:
            print(q["id"], "|", q["from"], "|", len(q["steps"]))
        return 0
    game = load(a.rom)
    names, items = {s.id: (s.name, s.props["atk_type"] & 0x7F) for s in game.spells()}, {i.id: i for i in game.items()}
    seen, rows = collections.Counter(), []
    for units, q, attack, never, always in compare(a.log, a.rom):
        if attack.command == ROM.FIGHT and attack.by.worn:
            held = attack.by.worn[0] if attack.by.worn[0] != NOT_HELD else attack.by.worn[1]
            name, kind = items[held].name, items[held].props["atk_type"] & 0x7F
        else:
            name, kind = ("Fight", 1) if attack.command == ROM.FIGHT else names[attack.spell]
        found = differences(units, q, attack, never, always)
        seen[bool(found)] += 1
        states = lambda k: "+".join(map(str, units[q[k]]["conditions"]))  # noqa: E731
        who = " ".join(f"{q[k]}{'(' + states(k) + ')' if states(k) else ''}" for k in ("by", "on"))
        rows.append((kind, name, who, q["sum"], attack.spell, units[q["on"]]["id"] if q["on"][0] == "e" else 0, found, q["got"], hit_chance(never)))
    print(f"{seen[False]} questions of {sum(seen.values())} have the ROM's answer")
    for kind, name, who, n, spell, target, found, got, _p in sorted(rows, key=lambda r: (r[0], str(r[1]), r[2])):
        for what, text in found if not a.all else found or [("same", str(got))]:
            print(f"  type {kind:02X} {name} {who}{f' x{n}' if n > 1 else ''} on {target}: {what} {text}")
    if a.save:
        with open(a.save, "w", encoding="utf-8", newline="\n") as f:
            json.dump(rows, f, indent=0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
