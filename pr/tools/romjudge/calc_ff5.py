"""The remaster's battle arithmetic against the ROM's, question by question: FF V (docs/ff5-battle-rules.md).

    python -m romjudge.calc_ff5 batch PORT --rom ROM --dll DLL OUT.json     (from tools/)
    python -m romjudge.calc_ff5 read LOG --rom ROM [--all] [--save FILE]

batch  a run for the workshop's runner: a party of the port's weapons before a few of its monsters, and the harness's `calc`
       (Ff5/HarnessCalc.cs) asking the game what every spell, every kind of weapon and a few states would do, many times each.
read   that run's log: the ROM is asked the same with the same fighters, and what isn't alike is listed, by attack type.
"""
import argparse
import collections
import json
import os
import sys

sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import ff5_ai  # noqa: E402
import ff5_ai_batch as BATCH  # noqa: E402
import ff5_idmap as M5  # noqa: E402
from audit.walker import REQFILE  # noqa: E402
import ff5snes as F5  # noqa: E402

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
