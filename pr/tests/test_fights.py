"""The fight runner (tools/audit/fights.py) without a game: which battles it plays, the batch it writes, what it reads
back from a run's log and what it calls a fault.

    python -m unittest tests.test_fights -v
"""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
from audit import ff5, fights  # noqa: E402

ROOM = "Map_1_1"
TABLES = {
    "monster_party": {i: {**{f"monster{k}": "0" for k in range(1, 10)}, **{f"monster{k + 1}": str(m) for k, m in enumerate(ms)}, "script_name": s}
                      for i, ms, s in ((10, [1, 1], "0"), (11, [2], "7"), (12, [3], "0"), (13, [4], "0"))},
    "monster": {i: {"mes_id_name": f"M{i}", "exp": "1"} for i in range(1, 5)},
    "script": {7: {"script_name": "sc_b_x"}},
}
TEXT = {"M1": "Goblin", "M2": "Siren", "M3": "Mimic", "M4": "Rare Mimic"}


class Seed(SimpleNamespace):
    def __init__(self, **kw):
        super().__init__(name="seed", owned={5}, pkg={"packs": {"1": {"party": 10}, "2": {"party": 11, "rare": {"party": 10}}}, "items": {"33": 133}},
                         chest=None, **kw)

    def table(self, name):
        return TABLES[name]

    def text(self, _name):
        return TEXT

    def script_names(self):
        return {9: "sc_box"}

    def room_ids(self):
        return {ROOM: 1}

    def room_files(self, _room):
        return {"sc_box.json"}

    def room_objects(self, _room):
        p = {"action_id": fights.CHEST, "content_id": 50, "content_num": 1, "script_id": 9, "entity_id": 4}
        return [{"x": 3, "y": 4, "props": p}, {"x": 3, "y": 4, "props": dict(p)}, {"x": 9, "y": 9, "props": dict(p, script_id=0, entity_id=5)}]

    def room_rel(self, room):
        return (room,)

    def json_file(self, *_rel):
        return {"Mnemonics": [{"mnemonic": "Msg"}, {"mnemonic": "Encount", "operands": {"iValues": [12, 13, 0], "sValues": ["after"]}}]}

    def snes_maps_of(self):
        return {ROOM: [(5, {})]}

    def area(self, _room):
        return ", A Cave"


class Ev:
    """Three events: 100 and 101 fight group 1 and do the same, 200 fights group 2 (with a rarer formation)."""
    BATTLES = {100: [1], 101: [1], 200: [2], 300: []}
    CMDS = {100: [("call", 101)], 101: [("battle", 1)], 200: [("wait", 0), ("battle", 2)]}

    def __init__(self, _seed):
        pass

    def roots(self):
        return {e: ["a trigger"] for e in self.BATTLES}

    def entry_events(self, entry):
        return [entry]

    ops = {"end": {"flow": "end"}}

    def cmds(self, e):
        return [SimpleNamespace(op=op, value=v, pos=1000 * e + k) for k, (op, v) in enumerate(self.CMDS.get(e, []))]

    def prim(self, c):
        return c.op

    def arg(self, c, _name):
        return c.value

    def effects(self, e):
        return SimpleNamespace(battles=self.BATTLES[e], rewards=[], warps=[], party=[], vehicles=[], bits=[], pr_ops=[], lines=[])


def played(_seed, asked, _evidence, _jobs):
    return [{"id": "x", "key": f["key"], "kind": "routed", "room": ROOM, "map": 1, "point": 1, "snes_map": 5, "target": "e1",
             "events": [f["detail"]["event"]], "near": None} for f in asked]


def fight(**kw):
    f = {"n": 1, "case": "c0000", "party": 11, "end": "Win", "over": True, "phase": "WinResult", "phases": ["Play", "WinResult"], "scripts": [],
         "forms": [{"at": 1.0, "party": 11, "monsters": [{"id": 2, "u": 0, "hp": 5, "max": 5, "x": .3, "y": .5, "w": .1, "h": .1, "drawn": True}]}],
         "unseen": {}, "outside": {}, "still": 1, "acts": 4, "down": 0, "exp": 1, "ap": 1, "gil": 1, "drops": [], "secs": 9, "game": 30, "now": None}
    return {**f, **kw}


class Fights(unittest.TestCase):
    def setUp(self):
        for target, new in ((fights, "Events"), (fights.walker, "cases"), (fights.walker, "_point")):
            p = mock.patch.object(target, new, {"Events": Ev, "cases": played, "_point": lambda *_a: 1}[new])
            p.start()
            self.addCleanup(p.stop)
        self.seed = Seed()

    def cases(self, **kw):
        return {c["key"]: c for c in fights.cases(self.seed, {}, **kw)[0]}

    def test_each_battle_once_its_rarer_formation_and_the_boxes(self):
        c = self.cases()
        self.assertEqual(sorted(c), ["box:Map_1_1:e4", "box:Map_1_1:e4:second", "event:100", "event:200", "event:200:second"])
        self.assertEqual(c["event:100"]["same"], [101])
        self.assertEqual((c["event:200"]["parties"], c["event:200:second"]["parties"], c["event:200:second"]["second"]), ([11], [10], True))
        self.assertEqual((c["box:Map_1_1:e4"]["parties"], c["box:Map_1_1:e4"]["content"]), ([12, 13], 50))

    def test_a_flag_the_next_event_clears_again_was_set(self):
        import types
        given = []
        ev = types.SimpleNamespace(effects=lambda _e: SimpleNamespace(bits=[(0x101, 1)], party=[]), by_chance=lambda _e: False, trades=lambda _e: False)
        g = {"bits": {0x22F: -1}, "items": {}, "got": [], "stuck": None}
        case = {"events": [681], "snes_map": 5, "after": 166}
        with mock.patch.object(fights, "Events", lambda _s: ev), mock.patch.object(fights, "play_of", lambda _c: 681), \
                mock.patch.object(fights.walker, "rewards_of", lambda *_a: []), \
                mock.patch.object(fights.walker, "against_snes", lambda _s, g, *_a: given.append(g["bits"])):
            fights.against(self.seed, case, g, [], {681: {"bits": {}}}, set(), {(0x101, 1), (0x101, -1), (0x22F, -1)})
            fights.against(self.seed, case, g, [], {681: {"bits": {}}}, set())
        self.assertEqual(given, [{0x101: 1}, {}])

    def test_every_event_and_only_what_no_other_port_had(self):
        self.assertIn("event:101", self.cases(every=True))
        known = {fights.signature(self.seed, p) for p in (10, 12, 13)}
        self.assertEqual(sorted(self.cases(known=known)), ["event:200"])

    def test_the_batch_leaves_the_battle_alone_and_ends_on_the_ending(self):
        todo = list(self.cases().values())
        last = {next(c["id"] for c in todo if c["key"] == "event:100")}
        doc = fights.batch("f", "port", "dll", todo, {}, ["fixture level party 99"], "C:/shots", per_launch=3, last=last)
        self.assertEqual([len(r["requests"]) for r in doc["runs"]], [4, 3])
        steps = [s for r in doc["runs"] for q in r["requests"] for s in q["steps"]]
        self.assertTrue(all("fight=own" in s for s in steps if s.startswith("snesev walk start")))
        self.assertFalse([s for s in steps if s.startswith(("endfight", "enemyhp"))])
        first = doc["runs"][0]["requests"][0]["steps"]
        self.assertEqual(first[-1], "snesev walk base")
        self.assertLess(first.index("fixture level party 99"), first.index("fights on auto"))
        self.assertEqual({doc["runs"][-1]["requests"][-1]["id"]}, last)

    def test_a_fight_a_countdown_starts_is_waited_for(self):
        self.assertFalse([c for c in self.cases().values() if c.get("clock")])
        with mock.patch.dict(Ev.CMDS, {200: [("unsupported", 300)], 300: [("battle", 2)]}):    # a timer's event
            c = self.cases()["event:200"]
        self.assertTrue(c["clock"])
        steps = fights.batch("f", "port", "dll", [c], {}, [], "C:/shots")["runs"][0]["requests"][1]["steps"]
        walk = next(i for i, s in enumerate(steps) if s.startswith("until walk"))
        self.assertIn('"over":true', steps[walk + 1])

    def test_a_countdown_the_event_stops_itself_starts_no_fight(self):
        start, stop = [{"m": "SysCall", "s": ["KIT:timer_start 0 1800 0 snesev:9"]}], [{"m": "SysCall", "s": ["KIT:timer_reset 0"]}]
        with mock.patch.dict(Ev.CMDS, {200: [("call", 300), ("wait", 0)], 300: [("unsupported", 400)], 400: [("battle", 2)]}):
            self.seed.pkg["pr_ops"] = {"300000": start}
            self.assertIn("event:200", self.cases())
            self.seed.pkg["pr_ops"]["200001"] = stop
            self.assertNotIn("event:200", self.cases())

    def test_the_party_leaves_the_ship_it_ended_on_and_goes_last(self):
        self.seed.pkg["pr_ops"] = {"200000": [{"m": "SysCall", "s": ["乗り物に乗る：飛空艇"]}]}
        todo = sorted(self.cases().values(), key=lambda c: c["key"] != "event:200")
        requests = fights.batch("f", "port", "dll", todo, {}, [], "C:/shots")["runs"][0]["requests"]
        self.assertTrue([r["from"] for r in requests[-2:]] and all("event:200" in r["from"] for r in requests[-2:]))
        self.assertEqual(requests[-1]["steps"][-2], "fixture dismount")
        self.assertNotIn("fixture dismount", requests[1]["steps"])

    def test_a_fight_behind_a_no(self):
        with mock.patch.dict(Ev.CMDS, {200: [("ask", 0), ("call", 300), ("end", 0), ("battle", 2)], 100: [("ask", 0), ("call", 101), ("end", 0)]}):
            c = self.cases()
        self.assertEqual([k for k, x in c.items() if x.get("answers") == [1]], ["event:200", "event:200:second"])
        steps = fights.batch("f", "port", "dll", [c["event:200"]], {}, [], "C:/shots")["runs"][0]["requests"][1]["steps"]
        self.assertEqual(steps[steps.index("snesev answer 1") + 1].split()[:3], ["snesev", "walk", "start"])

    def test_a_fight_under_a_standing_party_starts_with_the_event_before_it(self):
        flags = {300: [(7, 1), (9, 0)]}
        effects = lambda ev, e: SimpleNamespace(battles=Ev.BATTLES[e], rewards=[], warps=[], party=[], vehicles=[], bits=flags.get(e, []), pr_ops=[], lines=[])
        conditions = lambda *a: [dict(c, target="c6,5" if c["events"] == [200] else "e300", set=["+7", "-8"] if c["events"] == [200] else ["+9", "+5"]) for c in played(*a)]
        with mock.patch.object(Ev, "effects", effects), mock.patch.object(fights.walker, "cases", conditions):
            c = self.cases(after={200: (300, (0, 0))})["event:200"]
        self.assertEqual((c["target"], c["events"], c["set"]), ("e300", [200], ["-7", "-8", "+9", "+5"]))
        steps = fights.batch("f", "port", "dll", [c], {}, [], "C:/shots")["runs"][0]["requests"][1]["steps"]
        self.assertTrue(steps[steps.index("snesev answer 0 0") + 1].endswith("set=-7,-8,+9,+5 fight=own then stand=6,5"))

    def test_the_floor_before_an_npc_is_stepped_on_not_talked_to(self):
        tile, npc = ["tile", 8, 7, 1, -1, -1, 5], ["npc", 8, 6, 2, -1, -1, 5]
        c = {"target": "e5", "at": [8, 7], "map": 1, "snes_map": 9}
        def seed(*triggers):
            return SimpleNamespace(pkg={"maps": {"9": {"rooms": [{"id": 1, "dx": -2, "dy": -1, "triggers": list(triggers)}]}}})
        self.assertEqual(fights.by_cell(seed(tile, npc), c), "c6,6")
        self.assertEqual(fights.by_cell(seed(tile), c), "e5")                      # an object of its own
        self.assertEqual(fights.by_cell(seed(tile, npc), dict(c, at=[8, 6])), "e5")     # the NPC's own event
        on_it = seed(tile, npc)     # ... who stands on the step trigger's own cell
        on_it.pkg["entries"] = {str(npc[3]): {"cases": [[[], 77]]}}
        self.assertEqual([fights.by_cell(on_it, dict(c, events=[e])) for e in (77, 78)], ["e5", "c6,6"])

    def test_a_loss_is_a_launch_of_its_own_and_goes_on_to_a_new_game(self):
        todo = list(self.cases().values())[:2]
        doc = fights.batch("f", "port", "dll", todo, {}, [], "C:/shots", way="lose")
        self.assertEqual([len(r["requests"]) for r in doc["runs"]], [2, 2])
        self.assertIn("newgame", doc["runs"][0]["requests"][1]["steps"])
        self.assertNotIn("fights on auto", doc["runs"][0]["requests"][0]["steps"])

    def read(self, *lines):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.log")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            return fights.read_log(path)

    def test_a_log_is_read_case_by_case(self):
        out = self.read("[Error] before the first case", "[Info   :Kit] [fight] case c0000", "[fight] " + json.dumps(fight(over=False)),
                        "[Error  :x] NullReferenceException", "[fight] " + json.dumps(fight()),
                        "[walk] walk done c0000 | routed a; battle; seconds 9.0", "[fight] step stepped down from 1,2, field state Player",
                        "[fight] case c0001")
        self.assertEqual(out["c0000"]["walk"][:3], ["routed a", "battle", "seconds 9.0"])
        self.assertEqual((len(out["c0000"]["fights"]), len(out["c0000"]["errors"]), out["c0000"]["step"][:7]), (1, 1, "stepped"))
        self.assertEqual(out["c0001"]["fights"], [])

    def test_what_stands_behind_a_stuck_case_is_played_again(self):
        case = "[fight] case c000%d"
        done = "[walk] walk done c000%d | routed a; %s"
        out = self.read(case % 0, "[fight] " + json.dumps(fight()), done % (0, "battle"), case % 1, "[fight] " + json.dumps(fight(over=False, case="c0001")),
                        done % (1, "stuck a battle"), case % 2, case % 3)
        self.assertEqual(fights.held_up(out), ["c0002", "c0003"])
        # one that got its own battle all the same is its own
        out["c0003"]["fights"].append(fight(case="c0003"))
        self.assertEqual(fights.held_up(out), ["c0002"])
        self.assertEqual(fights.held_up(self.read(case % 0, "[fight] " + json.dumps(fight()), done % (0, "battle"), case % 1)), [])

    def judge(self, key="event:200", walk=("routed a", "battle"), step="stepped down", last=False, **kw):
        case = self.cases()[key]
        seen = {"walk": walk and list(walk), "fights": [fight(**kw)], "step": step, "errors": [], "under": None}
        with mock.patch.object(fights.walker, "rewards_of", lambda *_a: []):
            return fights.judge(self.seed, case, seen, {}, set(), last=last)[0]

    def test_the_last_battle_ends_at_its_victory(self):
        self.assertEqual(self.judge(walk=None, step="", last=True), [])
        self.assertIn("never came to its end", self.judge(walk=None, step="")[0])
        self.assertIn("ended Lose", self.judge(walk=None, step="", last=True, end="Lose")[0])

    def test_a_lost_fight_ends_its_event_and_a_new_game_starts(self):
        lost = ("[fight] case c0000", "[fight] " + json.dumps(fight(end="Lose")))
        new = ("[Info   :Kit] [snesev] start: New Game on map 1: start event 16", "[Info   :Kit] [snesev] done: 201 instructions, 1 PR scripts")
        for want, after in ((None, new), ("went on after the battle was lost", ("[Info   :Kit] [snesev] result won", *new)), ("no New Game", new[:1]), ("no New Game", ())):
            seen = self.read(*lost, *after)["c0000"]
            bad = fights.judge(self.seed, self.cases()["event:200"], seen, {}, set(), way="lose")[0]
            self.assertEqual([want in b for b in bad] if want else bad, [True] if want else [], (want, bad))

    def test_a_won_fight_is_no_fault(self):
        self.assertEqual(self.judge(), [])

    def test_what_is_a_fault(self):
        for want, kw in (("undrawn for 9 s", {"unseen": {"0:2": 9.0}}), ("outside the picture", {"outside": {"0:2": 9.0}}), ("ended Lose", {"end": "Lose"}), ("paid more than once", {"exp": 2}),
                         ("party 13 came", {"party": 13}), ("it began with nobody", {"forms": []}), ("can't walk", {"step": "no step from 1,2"}),
                         ("left the field hanging", {"step": "stepped down from 1,2, and the field didn't come back in 30 s (the field's state is ChangeMap)"}),
                         ("can't leave the cell", {"step": "stepped up from 1,2 (put there: no step from 1,18)", "walk": ["routed map 9: tile (3,4) object 0", "battle"]}),
                         ("didn't start the event", {"walk": ["own no action"]})):
            with self.subTest(want):
                self.assertIn(want, "; ".join(self.judge(**kw)))
        self.assertEqual(self.judge(unseen={"0:2": 1.0}), [])
        # (the walker puts the party on the one it talks to, a cell nobody stands on)
        self.assertEqual(self.judge(step="stepped up from 1,2 (put there: no step from 1,18)", walk=["routed map 9: npc (3,4) object 0", "battle"]), [])

    def test_a_monster_that_hands_over_at_once(self):
        first, then = ({"at": at, "party": 13, "monsters": [{"id": m}]} for at, m in ((3.2, 2), (4.5, 4)))
        self.assertEqual(self.judge(party=13, forms=[first, then]), [])
        self.assertIn("party 13 came", self.judge(party=13, forms=[then])[0])       # (that party from the start is another battle)

    def test_a_battle_begun_again_is_one(self):
        seen = {"walk": ["routed a", "battle"], "fights": [fight(end="Restart"), fight(end="Restart"), fight()], "step": "stepped down", "errors": [], "under": None}
        self.assertEqual([f["end"] for f in fights.fought(seen)], ["Win"])
        self.assertIn("ended Restart", self.judge(end="Restart")[0])        # never won

    def test_a_chests_content_comes_once(self):
        kw = dict(key="box:Map_1_1:e4", party=12, forms=[{"at": 1, "party": 12, "monsters": [{"id": 3}]}])
        self.assertEqual(self.judge(walk=["own action started", "item 50 1"], **kw), [])
        self.assertEqual(self.judge(walk=["own action started", "item 50 2"], drops=[[50, 1]], **kw), [])
        self.assertIn("came 2 time(s)", self.judge(walk=["own action started", "item 50 2"], **kw)[0])
        self.assertIn("came 0 time(s)", self.judge(walk=["own action started"], **kw)[0])

    def test_the_table(self):
        case = self.cases()["event:100"]
        seen = {"walk": [], "fights": [fight(party=10)], "step": "", "errors": [], "under": None}
        row = fights.row_of(self.seed, case, seen, [], [])
        self.assertIn("| event 100 (and 1 that do the same) | A Cave (Map_1_1) | Goblin x2 | - | 30 s | good |", fights.table([row]))
        waiting = dict(fights.row_of(self.seed, case, {"fights": []}, [], []), key="event:99")
        lines = fights.table([row, waiting]).splitlines()
        self.assertIn("| event 99 (and 1 that do the same) | A Cave (Map_1_1) | Goblin x2 | - | - | not played |", lines[2])
        self.assertIn("event 100", lines[3])



class MonsterData(unittest.TestCase):
    """ff5.audit: a stat the porter never wrote is a finding on every boss the mod gave another one."""

    def ports(self, ported):
        ids = SimpleNamespace(monster=lambda i: i + 1)

        def game(mult):
            stats = [{**dict.fromkeys(ff5.STATS, 0), "hp": 100 + 3 * i, "attack_mult": mult.get(i, i % 7)} for i in range(40)]
            return SimpleNamespace(monsters=lambda: [SimpleNamespace(id=i, props=p, gfx=bytes(5)) for i, p in enumerate(stats)])
        rows = {i + 1: {"id": str(i + 1), "hp": str(100 + 3 * i), "attack_count": str(i % 7)} for i in range(40)}
        new = {k: {**r, **ported.get(k, {})} for k, r in rows.items()}
        port = SimpleNamespace(text=lambda _n: {}, vanilla_table=lambda _t: rows, table=lambda _t: new)
        return ff5.audit(game({}), lambda _p: game({5: 60}), ids)(port)

    def test_a_stat_left_behind(self):
        found = self.ports({})
        self.assertEqual([(f["detail"]["row"], f["detail"]["column"], ff5.field_name(f)) for f in found],
                         [(6, "attack_count", "attack_mult")])
        self.assertEqual(self.ports({6: {"attack_count": "60"}}), [])


if __name__ == "__main__":
    unittest.main()
