"""The ROM judge (tools/romjudge): vanilla's own battle code, run, against numbers known from its formulas; a port's rows
judged by it; a battle ledger judged by it. Most of it needs the US ROM, the PR's tables and the .NET SDK.

    python -m unittest tests.test_romjudge -v
"""
import copy
import csv
import io
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import idmap as M  # noqa: E402
import prdata as P  # noqa: E402
from romjudge import attacks as A  # noqa: E402
from romjudge import log as L  # noqa: E402
from romjudge.ff6 import Attack, Game, Unit  # noqa: E402

READY = os.path.exists(P.VANILLA_ROM) and os.path.exists(os.path.join(P.MASTER, "ability.csv")) and shutil.which("dotnet")
FIRE, DEMI, CURE, METEOR = 0x00, 0x10, 0x2D, 0x13
LAUNCHER, MANTRA = 0xCD, 0x61


def ledger(**hit):
    row = {"seq": "1", "time": "2026-12-27T10:00:00.000", "kind": "hit", "atk_side": "P", "atk_id": "7", "atk": "Celes", "ability": str(M.spell(FIRE)),
           "tgt_side": "P", "tgt_id": "2", "tgt": "Locke", "result": "hit", "value": "500", "value_kind": "hp",
           "atk_stats": "lv=30 vigor=40 magic=40 stamina=30 attack=10 defense=50 mdef=50 hp=900 hpmax=900",
           "tgt_stats": "lv=30 vigor=40 magic=40 stamina=30 attack=10 defense=50 mdef=0 hp=900 hpmax=900 st=Slow"}
    return {**row, **{k: str(v) for k, v in hit.items()}}


class Ledger(unittest.TestCase):
    def test_a_hit_of_the_ledger(self):
        r = L.ledger_row(ledger())
        self.assertEqual((r["kind"], r["atk_lv"], r["atk_magic"], r["tgt_mdef"], r["value"], r["hit"]), ("magic", "30", "40", "0", "500", "Hit"))
        r = L.ledger_row(ledger(result="heal", value=-80, tgt_side="E", tgt_id=12))
        self.assertEqual((r["kind"], r["value"], r["hit"], r["tgt"]), ("heal", "80", "Recovery", "monster 12"))

    def test_what_is_no_attack_of_the_roms(self):
        for other in ({"kind": "act"}, {"ability": ""}, {"value_kind": "mp"}, {"atk_stats": ""}, {"value": ""}):
            self.assertIsNone(L.ledger_row(ledger(**other)))


class HpLost(unittest.TestCase):
    """The number a hit shows against what its target's HP lost."""
    def lost(self, *hits):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.csv")
            with open(path, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, list(ledger(src="", tgt_hp_before="", tgt_hp_after="", tgt_hp_max="", tgt_slot="")))
                w.writeheader()
                w.writerows(ledger(**{"src": "function", "tgt_hp_max": 9999, "tgt_slot": 1, **h}) for h in hits)
            return L.unapplied(path)

    def test_a_number_the_hp_did_not_follow(self):
        got = self.lost(dict(value=9373, tgt_hp_before=9999, tgt_hp_after=5000))
        self.assertEqual(got[("P", str(M.spell(FIRE)))], ((1, 1), "9373 shown on Locke, whose HP went from 9999 to 5000"))

    def test_what_agrees(self):
        both = dict(tgt_hp_before=900, tgt_hp_after=830)
        self.assertEqual(self.lost(dict(value=30, **both), dict(value=40, **both)), {})               # two hits of one act
        self.assertEqual(self.lost(dict(value=9999, tgt_hp_before=900, tgt_hp_after=0)), {})          # down
        self.assertEqual(self.lost(dict(value=500, result="heal", tgt_hp_before=9900, tgt_hp_after=9999)), {})
        self.assertEqual(self.lost(dict(value=80, result="heal", tgt_hp_before=100, tgt_hp_after=180)), {})
        self.assertEqual(self.lost(dict(value=0, result="miss", tgt_hp_before=900, tgt_hp_after=800)), {})
        self.assertEqual(self.lost(dict(value=70, src="act", tgt_hp_before=900, tgt_hp_after=870)), {})   # poison, by its popup


class SeedRom(unittest.TestCase):
    """A randomizer's seeds: only one that kept its SNES ROM is judged, and against that ROM."""
    def test_a_seed_that_kept_its_rom(self):
        from unittest import mock
        from audit import ff6
        with tempfile.TemporaryDirectory() as tmp:
            dest, env = os.path.join(tmp, "cup"), {}
            put = ff6.keep_rom(dest, env)
            os.makedirs(dest)
            port, asked = SimpleNamespace(dir=dest), []
            with mock.patch.object(A, "compare", lambda rom, *_a, **_k: asked.append(rom) or []):
                self.assertEqual(ff6.seed_damage()(port), [])
                self.assertEqual(asked, [])
                with open(env["FFPR_KEEP_ROM"], "wb") as f:     # as the seed tool does
                    f.write(b"rom")
                put()
                ff6.seed_damage()(port)
            self.assertEqual(asked, [os.path.join(dest, "seed.sfc")])
            self.assertEqual(os.listdir(tmp), ["cup"])


@unittest.skipUnless(READY, "needs the US ROM, the PR's tables and .NET")
class Vanilla(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game(P.VANILLA_ROM)

    def test_a_spells_damage(self):
        """Terra's Fire: 4 x power + level x magic x power / 32, then the roll 224-255 / 256 (+ 1) and Magic Defense."""
        by = Unit(level=30, magic=40, actor=0)
        plain, shell, cure, one, three = self.game.attacks([
            Attack(FIRE, by, Unit()), Attack(FIRE, by, Unit(states=("shell",))), Attack(CURE, by, Unit(actor=1, hp=100)),
            Attack(FIRE, Unit(), Unit(actor=1)), Attack(FIRE, Unit(), Unit(actor=1), targets=3)])
        power = self.game.data[self.game.spells + 14 * FIRE + 6]
        most = (4 * power + 30 * 40 * power // 32) * 255 // 256 + 1
        self.assertAlmostEqual(plain.damage[1], most, delta=3)
        self.assertAlmostEqual(shell.damage[1], most * 170 // 256, delta=3)
        self.assertAlmostEqual(three.damage[1], one.damage[1] // 2, delta=3)
        self.assertIsNone(cure.damage)
        self.assertGreater(cure.heal[0], 0)

    def test_a_share_of_the_hp(self):
        half = self.game.attacks([Attack(DEMI, Unit(actor=0), Unit(hp=3000))])[0]
        self.assertEqual(half.damage, (1500, 1500))

    def judge(self, change=None, rules=None, spells=(FIRE, DEMI, METEOR, LAUNCHER)):
        """The verdicts on vanilla's port of itself, with some rows changed: {ability: {column: value}}."""
        rows = copy.deepcopy(P.Table("ability").rows)
        for k, columns in (change or {}).items():
            rows[k].update(columns)
        table = lambda name: SimpleNamespace(rows=rows) if name == "ability" else P.Table(name)  # noqa: E731
        return {v.spell: v for v in A.compare(P.VANILLA_ROM, table, rules, spells=set(spells))}

    def test_a_heal_for_the_whole_party(self):
        """It is cast by one of them on all four, as its targets are picked, and not on whom it would be moved from."""
        game = Game(P.VANILLA_ROM)
        at = game.spells + A.RECORD * MANTRA
        picked = A.points(game, bytes(game.data[at:at + A.RECORD]), SimpleNamespace(only=None, hits=(1,), by=None))
        self.assertEqual({(a[1].actor, a[2].actor, a[3]) for a in picked}, {(0, 1, 4)})
        got = game.attacks([Attack(MANTRA, Unit(hp=3000, actor=0), Unit(hp=100, actor=1), 4)])[0]
        self.assertEqual(got.heal, (1000, 1000))         # his HP over the three others

    def test_the_plain_game_passes(self):
        got = self.judge()
        self.assertEqual({got[s].what for s in (FIRE, DEMI, METEOR)}, {"same"})
        self.assertEqual(got[LAUNCHER].what, "remaster")     # its rockets are one in the remaster

    def test_a_row_that_deals_something_else(self):
        fire, demi = M.spell(FIRE), M.spell(DEMI)
        power = int(P.Table("ability").rows[fire]["standard_value"])
        got = self.judge({fire: {"standard_value": str(2 * power)}, demi: {"battle_function_group_id": "0"}})
        self.assertEqual((got[FIRE].what, got[DEMI].what, got[METEOR].what), ("differs", "differs", "same"))
        self.assertAlmostEqual(got[FIRE].ratio, 2, delta=0.05)
        self.assertEqual(got[DEMI].ratio, 0)

    def test_the_plugins_rules_count(self):
        """A rule makes up for a row, or spoils it."""
        rockets = {M.spell(LAUNCHER): {"hits": {"base": 8, "random": True}}}
        self.assertEqual(self.judge(rules=rockets, spells=[LAUNCHER])[LAUNCHER].what, "same")
        got = self.judge(rules={M.spell(FIRE): {"times": {"humans": 2}}, M.spell(DEMI): {"amount": {"fixed": 500}}}, spells=[FIRE, DEMI])
        self.assertAlmostEqual(got[FIRE].ratio, 2, delta=0.05)      # on a character, who is one
        self.assertIn("the port: damage 500", got[DEMI].text)

    def test_an_attack_with_an_ability_of_its_own(self):
        """A mod that uses an attack's place for another one gives it another ability: the usual one isn't the ROM's then."""
        self.assertEqual(L.moved("131:6131,138:"), {131: 6131, 138: None})
        row = {**L.ledger_row(ledger()), "aimed": 1}
        self.assertEqual([len(L.judge(self.game, [row], m)) for m in (None, {FIRE: 6131})], [1, 0])

    def test_a_ledger_of_real_play(self):
        """Numbers the ROM can give pass (a Shell too, which is only tried); one off by a factor is listed by its attack."""
        by, on = Unit(level=30, vigor=40, magic=40, stamina=30, actor=6), Unit(level=30, stamina=30, defense=50, mdef=0, actor=1)
        right = self.game.attacks([Attack(FIRE, by, on)])[0].damage[1]
        hits = [ledger(value=right), ledger(value=right * 170 // 256, time="2026-12-27T10:01:00.000"),
                ledger(value=3 * right, time="2026-12-27T10:02:00.000")]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ledger.csv")
            text = io.StringIO()
            w = csv.DictWriter(text, list(hits[0]))
            w.writeheader()
            w.writerows(hits)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text.getvalue())
            judged = L.gear(L.judge(self.game, L.rows(path)))
        self.assertEqual([why for *_, why in judged], ["", "Shell", None])
        self.assertIn("1 of 3", L.report(judged, str)[0])


if __name__ == "__main__":
    unittest.main()
