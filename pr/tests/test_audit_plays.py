"""The audit's plays of an event (tools/audit compare.py, snes_ff5.py): every answer, draw and purse is compared, on both
sides alike, and an event the SNES run didn't come to the end of fails the audit until the baseline names it. A made-up port
and made-up records: no game files, no ROM.

    python -m unittest tests.test_audit_plays -v
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(os.path.dirname(HERE), "tools"), HERE]
from audit import compare, gate, snes_ff5, walker  # noqa: E402
from audit.events import Events  # noqa: E402
from audit.snes_ff5 import Play  # noqa: E402
from test_audit_left import ram  # noqa: E402
import ff5_events as EV  # noqa: E402

CASTLE, TOWER = 90, 91
TALK, ASK, DEAL, DRAW, CLOCK, TIME_UP, CHARM, SAIL, INN = range(1, 10)
CODE = {TALK: [0xA2, 0x20], ASK: [0xF0, 1, 0, 0xCD, DEAL, 0], DEAL: [0xA2, 0x21], DRAW: [0xF1, 3] + 4 * [0xA2, 0x20, 0xFF, 0xFF],
        CLOCK: [0xD7, 6, TIME_UP, 0],
        TIME_UP: [0xBF, 0], CHARM: [0xA2, 0x22], SAIL: [0xD1, 9, CLOCK, 0], INN: [0xAD, 5]}
CODE = {e: bytes(b) + b"\xFF" for e, b in CODE.items()}
AT = {e: sum(len(CODE[x]) for x in range(1, e)) for e in CODE}
# what each event leaves, both games alike: {event: a function of its play}
LEAVES = {
    TALK: lambda p: ["bit +20"], DEAL: lambda p: ["bit +21"], CHARM: lambda p: ["bit +22"], CLOCK: lambda p: [], SAIL: lambda p: [],
    ASK: lambda p: [] if p.answers[:1] == (1,) else ["bit +21"],
    DRAW: lambda p: ["bit +3%d" % p.draw], TIME_UP: lambda p: ["over"],
    INN: lambda p: ["gil -300"] if p.gil and not any(p.answers) else [],
}


class Seed:
    """A port whose castle has a trigger for each event but the timer's and the item's."""
    code, events = b"".join(CODE[e] for e in sorted(CODE)), [None] + [AT[e] for e in sorted(CODE)]
    dl, report, info, dir = EV.dialect({}), {}, {}, ""
    dl["ops"]["F0"] = {"name": "ask", "prim": "ask", "size": 3, "flow": "next", "cls": "", "args": [["dlg", "w"]]}

    def __init__(self, script=None):
        starts = (TALK, ASK, DRAW, CLOCK, INN)
        self.pkg = {"maps": {str(CASTLE): {"rooms": [{"id": 1, "name": "Map_1_1", "dx": 0, "dy": 0, "entities": {},
                                                      "triggers": [["tile", e, 5, 100 + e, 0, -1, 40] for e in starts]}],
                                           "tiles": [[e, 5, 100 + e] for e in starts], "npcs": []}},
                    "entries": {str(100 + e): {"cases": [[[], e]]} for e in CODE}, "exits": {}, "start": {"gil": 200},
                    "item_events": {"1700": {"entry": 100 + CHARM, "deny_snes_maps": []}}, "events": self.events,
                    "pr_ops": {str(AT[CLOCK]): {"ops": [{"mnemonic": "SetTimer", "operands": {"iValues": [], "rValues": [6.0],
                                                                                             "sValues": ["sc_time"]}}]}} if script else {}}
        self.owned, self.script = {CASTLE}, script

    def place(self, m):
        return f"SNES map {m}"

    def table(self, name, game=False):
        return {}

    def met(self, room, entity):
        return {True}

    def room_rel(self, room):
        return (room,)

    def json_file(self, *rel):
        return self.script


class Audit(unittest.TestCase):
    def setUp(self):
        self.tmp, self.seed = tempfile.mkdtemp(prefix="audit-plays-"), Seed()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stopped, self.port, self.played = {}, {}, []       # {event: how the SNES run ended}, {play: the port's trace}

    def record(self, p):
        if p.event in self.stopped:
            return {"start_bits": "00" * 192, "frames": 9000, "trace": ["stuck"], "stopped": self.stopped[p.event], "asked": [],
                    "ram": {"start": ram(), "end": ram(), "after": ram()}}
        return {"start_bits": "00" * 192, "frames": 60, "trace": LEAVES[p.event](p), "ram": {"start": ram(), "end": ram()},
                "asked": list(self.asked(p))}

    @staticmethod
    def asked(p):
        """The answers of a play: the question's or the inn's."""
        return (p.answers + (0,))[:1] if p.event in (ASK, INN) else ()

    def runs(self, _seed, todo, starts, _marker, _work):
        out = {}
        for p in todo:
            asked = self.asked(p)
            poor = ["end 200 gil of 300"] if p.event == INN and not p.gil and not any(p.answers) else ["end return"]
            out[p] = {"trace": [f"choice {a} of 2" for a in asked] + self.port.get(p, LEAVES[p.event](p)) + poor, "error": None,
                      "running": False, "acts": [["asked", AT[p.event]] for _a in asked]}
            self.assertEqual(starts[p.event], "00" * 192)
        return out

    def audit(self, seed=None):
        def snes_records(_seed, _image, todo, _cache, _workers=None, _say=None):
            self.played += todo
            return {p: self.record(p) for p in todo}, 500
        image = os.path.join(self.tmp, "rom.sfc")
        with open(image, "wb") as f:
            f.write(bytes(EV.hirom(EV.MAP_PROPS) + EV.MAP_PROPS_SIZE * 128))
        with mock.patch.object(compare, "snes_records", snes_records), mock.patch.object(compare, "vm_records", self.runs), \
                mock.patch.object(snes_ff5, "event_key", lambda seed, e, m: f"e{e}"):
            return compare.run(seed or self.seed, image, work=self.tmp)

    def gating(self, seed=None):
        return {f["key"].split("/", 1)[1]: f["text"] for f in self.audit(seed) if f["severity"] in gate.GATING}


class EveryWay(Audit):
    def test_every_event_and_every_way(self):
        """The timers' events and the items' too; each answer, each draw, and the gil an inn asks."""
        self.assertEqual(self.gating(), {})
        self.assertEqual(sorted((p.event, p.tag()) for p in self.played),
                         [(TALK, ""), (ASK, ""), (ASK, "-a1"), (DRAW, "-d0"), (DRAW, "-d1"), (DRAW, "-d2"), (DRAW, "-d3"), (CLOCK, ""),
                          (TIME_UP, ""), (CHARM, ""), (INN, ""), (INN, "-a0-g800"), (INN, "-a1")])

    def test_a_fault_behind_the_other_answer(self):
        self.port[Play(ASK, (1,))] = ["bit +21"]
        got = self.gating()
        self.assertEqual(set(got), {f"flags/event:e{ASK}-a1"})
        self.assertIn("answers no): flags differ: only the port +021", got[f"flags/event:e{ASK}-a1"])

    def test_a_fault_behind_one_draw(self):
        self.port[Play(DRAW, draw=2)] = []
        self.assertEqual(set(self.gating()), {f"flags/event:e{DRAW}-d2"})

    def test_a_fault_only_a_full_purse_sees(self):
        self.port[Play(INN, (0,), 800)] = []
        got = self.gating()
        self.assertEqual(set(got), {f"gil/event:e{INN}-a0-g800"})
        self.assertIn("answers yes; with 800 gil): the SNES party's gil changes by -300, the port's by 0", got[f"gil/event:e{INN}-a0-g800"])

    def test_the_same_fault_whatever_is_answered_is_said_once(self):
        self.port[Play(ASK)], self.port[Play(ASK, (1,))] = ["bit +21", "bit +40"], ["bit +40"]
        self.assertEqual(set(self.gating()), {f"flags/event:e{ASK}"})

    def test_a_game_that_is_over_on_one_side(self):
        self.port[Play(TIME_UP)] = []
        self.assertEqual(self.gating(), {f"over/event:e{TIME_UP}": f"event {TIME_UP} (the timer of event {CLOCK}; nothing a player sees): "
                                         "on the SNES the game is over there (the credits, or a game over), in the port it goes on"})

    def test_a_timer_left_to_the_remasters_own_script(self):
        """The port's run of the event isn't what plays there: the script is held to how the event ends."""
        self.port[Play(TIME_UP)] = []
        line = lambda *s: {"mnemonic": "SysCall", "operands": {"sValues": list(s)}}        # noqa: E731
        with mock.patch.dict(EV.TIME_UP, {TIME_UP: "sc_time"}):
            self.assertEqual(self.gating(Seed({"Mnemonics": [line(EV.GAME_OVER)]})), {})
            self.assertEqual(set(self.gating(Seed({"Mnemonics": [line("else")]}))), {f"over/event:e{TIME_UP}"})

    def test_a_question_that_comes_round_again(self):
        """No, ask again; the event isn't followed round for good, and more ways than are played is said."""
        def vm(*asked):
            return {"trace": [f"choice {a} of 2" for _at, a in asked], "acts": [["asked", at] for at, _a in asked]}
        self.assertEqual(compare.other_plays(Play(ASK), vm((7, 0), (9, 0))), [Play(ASK, (1,)), Play(ASK, (0, 1))])
        self.assertEqual(compare.other_plays(Play(ASK, (1,)), vm((7, 1), (7, 0), (9, 0))), [Play(ASK, (1, 0, 1))])
        with mock.patch.object(compare, "MOST", 1):
            self.assertIn(f"unrecorded/event:e{ASK}", self.gating())


class Skipped(Audit):
    """An event nobody compared stops the audit."""

    def gate(self, accepted=()):
        folder, base = os.path.join(self.tmp, "port"), os.path.join(self.tmp, "baseline.json")
        os.makedirs(folder, exist_ok=True)
        with open(base, "w", encoding="utf-8") as f:
            json.dump({"accepted": dict(accepted)}, f)
        profile = gate.Profile("made-up", __file__, self.tmp, [{"name": "port"}], None, lambda d: self.seed, {"snes": lambda seed: self.audit()})
        profile.baseline = base
        # (one at a time: the made-up audit is in this process only, and a process of its own is started where memory allows)
        with mock.patch.object(gate, "seeds", lambda *a, **k: [folder]), mock.patch.object(gate, "at_once", lambda *a: 1), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            return gate.run(profile), out.getvalue()

    def test_a_newly_skipped_event_fails(self):
        self.assertEqual(self.gate()[0], 0)
        self.stopped[TALK] = {"at": 0xC81234, "op": 0xA1, "menu": 2}
        code, said = self.gate()
        self.assertEqual(code, 1)
        self.assertIn(f"snes/unrecorded/event:e{TALK}", said)
        self.assertIn("the SNES run did not finish: it stood at command A1 (shop) at C81234, menu 2 open, 9000 frames in: not compared", said)
        code, said = self.gate({f"snes/unrecorded/event:e{TALK}": "a reason"})
        self.assertEqual(code, 0)
        self.stopped[DRAW] = None           # (known is that one event, not the next)
        self.assertEqual(self.gate({f"snes/unrecorded/event:e{TALK}": "a reason"})[0], 1)

    def test_one_the_snes_never_came_to_fails(self):
        whole = self.record
        with mock.patch.object(self, "record", lambda p: {"trace": ["no start"], "frames": 0, "start_bits": None} if p.event == TALK else whole(p)):
            with mock.patch.object(self, "runs", lambda seed, todo, starts, *a: Audit.runs(self, seed, {p: 0 for p in todo if starts[p.event]}, starts, *a)):
                code, said = self.gate()
        self.assertEqual(code, 1)
        self.assertIn("the SNES run never came to it: not compared", said)

    def test_the_question_count(self):
        """Both sides are given the same answers: one that asks more goes its own way."""
        seed, rec = self.seed, {"trace": [], "start_bits": "00" * 192, "map": CASTLE, "asked": [0]}
        self.assertEqual([r for r, _s, _t in compare.differences(seed, ASK, rec, {"trace": ["choice 0 of 2"]}, {})], [])
        self.assertEqual([r for r, _s, _t in compare.differences(seed, ASK, rec, {"trace": []}, {})], ["questions"])
        del rec["asked"]                    # (an older recorder's)
        self.assertEqual(compare.differences(seed, ASK, rec, {"trace": []}, {}), [])


class Kept(Audit):
    def test_two_events_that_start_each_other_keep_apart(self):
        """A timer's event that sets a timer for the one before: the same events in both, two records."""
        key = lambda e: snes_ff5.event_key(self.seed, e, CASTLE)                   # noqa: E731
        self.seed.code = b"".join(bytes(b) for b in ([0xA2, 0x20, 0xD1, 9, 2, 0, 0xFF], [0xA3, 0x20, 0xD1, 9, 1, 0, 0xFF]))
        self.seed.events = [None, 0, 7]
        ev = Events(self.seed)
        self.assertEqual(ev.calls(1), ev.calls(2))
        self.assertNotEqual(key(1), key(2))

    def test_an_older_record_that_finished_still_counts(self):
        whole = {"trace": ["bit +20"], "ram": {"start": "", "end": ""}}

        def keep(rec, version):
            with open(compare.record_path(self.tmp, "k", version), "w", encoding="utf-8") as f:
                json.dump(rec, f)
        old, new = snes_ff5.FINISHED, snes_ff5.VERSION
        self.assertIsNone(compare.kept(self.tmp, "k", True))
        keep(whole, old)
        self.assertEqual(compare.kept(self.tmp, "k", True), whole)
        self.assertIsNone(compare.kept(self.tmp, "k", False))              # (it can end the game, or was given something)
        keep(dict(whole, trace=["stuck"]), old)
        self.assertIsNone(compare.kept(self.tmp, "k", True))
        keep(dict(whole, trace=["stuck"]), new)
        self.assertEqual(compare.kept(self.tmp, "k", True)["trace"], ["stuck"])   # (this recorder's own word)

    def test_what_a_timer_starts_is_not_a_part_of_the_event(self):
        ev = Events(self.seed)
        self.assertEqual((ev.within(ASK), ev.timers(ASK)), ({ASK, DEAL}, []))
        self.assertEqual((ev.within(SAIL), ev.timers(SAIL)), ({SAIL}, [CLOCK]))
        got = compare.started(self.seed, {SAIL: (CASTLE, 1, 2, "a tile")})
        self.assertEqual({e: at[3] for e, at in got.items()},
                         {CLOCK: f"the timer of event {SAIL}", TIME_UP: f"the timer of event {CLOCK}", CHARM: "item content 1700"})


class Game:
    """The RAM a hand looks at."""

    def __init__(self):
        self.ram = bytearray(0x2000)

    def rd(self, a):
        return self.ram[a]

    def wr(self, a, v):
        self.ram[a] = v


class Hands(unittest.TestCase):
    def hands(self, *answers, name=(0x0990, b"BARTZ\xFF")):
        base = snes_ff5.Base(b"", 0, b"", 0, 500, name)
        return Game(), snes_ff5.Hands(base, b"", answers)

    def test_a_question_gets_its_answer(self):
        g, h = self.hands(1)
        self.assertEqual({h.button(g, f, 0x00) for f in range(12)}, {"a", None})
        for want in ("b", "a"):                     # the answer given, then the first one
            g.ram[snes_ff5.QUESTION] = 0x80
            self.assertEqual({h.button(g, f, snes_ff5.ASK) for f in range(12)}, {want, None})
            g.ram[snes_ff5.QUESTION] = 0
            self.assertEqual({h.button(g, f, snes_ff5.ASK) for f in range(12)}, {"a", None})
        self.assertEqual(h.asked, [1, 0])

    def test_a_shop_is_left(self):
        g, h = self.hands()
        g.ram[snes_ff5.NMI_BANK], g.ram[snes_ff5.MENU] = snes_ff5.MENU_BANK, snes_ff5.SHOP_MENU
        self.assertEqual({h.button(g, f, 0xA0) for f in range(12)}, {"b", None})
        self.assertEqual(h.asked, [])

    def test_the_name_the_mod_asks_for(self):
        for answers, letters in ((), b"BARTZ\xFF"), ((1,), bytes(6)):
            g, h = self.hands(*answers)
            g.ram[snes_ff5.NMI_BANK], g.ram[snes_ff5.MENU] = snes_ff5.MENU_BANK, snes_ff5.NAME_MENU
            keys = [h.button(g, f, 0x7A) for f in range(60)]
            self.assertEqual([k for i, k in enumerate(keys) if k and k != keys[i - 1]], ["right", "right", "a"])
            self.assertEqual(bytes(g.ram[0x0990:0x0996]), letters)
            self.assertEqual(h.asked, [len(answers)])


class InTheGame(unittest.TestCase):
    """The walker plays an event the way it is asked to."""

    def test_the_answers_go_in_before_the_case_and_out_after_it(self):
        self.assertEqual([walker.event_play(t) for t in ("67", "67:1", "67:0,1")], [Play(67), Play(67, (1,)), Play(67, (0, 1))])
        case = {"id": "c0000", "key": "k", "kind": "routed", "room": "R", "map": 5, "point": 1, "snes_map": CASTLE, "target": "e1", "events": [ASK]}
        steps = lambda **more: walker.batch("b", "P", "D", [dict(case, **more)], {})["runs"][0]["requests"][1]["steps"]     # noqa: E731
        self.assertEqual([s.split()[:3] for s in (steps(answers=[1, 0])[0], steps(answers=[1, 0])[-1])],
                         [["snesev", "answer", "1"], ["snesev", "answer"]])
        self.assertFalse([s for s in steps() if s.startswith("snesev answer")])
        self.assertEqual(walker.case_plays(dict(case, answers=[1])), {ASK: Play(ASK, (1,))})

    def test_an_ending_the_time_was_too_short_for(self):
        stuck, over, on = ["routed x", "stuck the VM's event"], {ASK: {"trace": ["over"]}}, {ASK: {"trace": ["bit +020"]}}
        self.assertEqual([walker.cut_short(*a) for a in ((stuck, over), (stuck, on), (["routed x"], over))], [True, False, False])


if __name__ == "__main__":
    unittest.main()
