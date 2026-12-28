"""What the FF VI porter takes from a mod's spell that the template's row used to decide (port_spells.effect_fields,
fraction_func, effect_programs, the Reflect and menu bits; spell audit 2026-12-18): the MP bit, the special effect's
process_prog, fractions of HP, X-Zone's banish, invalid_reflection and the menu. Offline, seconds; the checks against
vanilla's data skip without the US ROM in rom/vanilla and the PR's tables in vanilla/.

    .venv/Scripts/python -m unittest tests.test_port_spell_effects -v
"""
import os
import sys
import unittest
from collections import defaultdict
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import port_misses  # noqa: E402
import port_spells as PS  # noqa: E402
import prdata as P  # noqa: E402

HAVE_DATA = os.path.exists(P.VANILLA_ROM) and os.path.exists(os.path.join(P.MASTER, "ability.csv"))


def spell(effect=0xFF, flags1=0, flags2=0, flags3=0, power=0, targets=0x43, id=0):
    return SimpleNamespace(id=id, effect=effect, flags1=flags1, flags2=flags2, flags3=flags3, power=power, targets=targets)


class FakeFunctions:
    """A function_group table with fsig's shape and SpellPorter.function_group's numbering."""
    def __init__(self, groups):
        self.rows = {}
        for gid, funcs in groups.items():
            self.add(gid, funcs)

    def add(self, gid, funcs):
        row = {"id": str(gid)}
        for k in (1, 2, 3):
            f = funcs[k - 1] if k <= len(funcs) else [0, 0, 0, 0]
            for c, v in zip(("id", "value1", "value2", "value3"), f):
                row[f"function{k}_{c}"] = str(v)
        self.rows[gid] = row

    def __getitem__(self, gid):
        return self.rows[gid]


def porter(groups, impl=None, progs=(), fixed=None):
    fg = FakeFunctions(groups)
    p = SimpleNamespace(fg=fg, effect_impl=impl or {}, effect_progs=set(progs), fixes=defaultdict(list),
                        profile=SimpleNamespace(fixed_spell_heals=fixed or {}))

    def function_group(funcs):
        gid = max(fg.rows) + 1
        fg.add(gid, funcs)
        return gid
    p.function_group = function_group
    p.fixed_by_plugin = lambda *a: PS.SpellPorter.fixed_by_plugin(p, *a)
    p.rule = PS.SpellPorter.rule
    PS.effect_rules.clear()
    port_misses.REC.reset()
    return p


def row(group, prog="None", sv="0", boss="0"):
    return {"battle_function_group_id": str(group), "process_prog": prog, "standard_value": sv, "invalid_boss": boss,
            "data_a": "0", "data_b": "0", "data_c": "0"}


def run(p, t, trow, b):
    new = dict(trow)
    PS.SpellPorter.effect_fields(p, t, trow, b, new, "test")
    return new, PS.fsig(p.fg, int(new["battle_function_group_id"]))


class PluginRules(unittest.TestCase):
    """What a row can't hold goes to the plugin as a rule."""

    def test_steps_by_another_divisor(self):
        impl = {0x1E: {"prog": "WALK_COUNT", "data": ("0", "0", "0"), "boss": "0"}}
        mine = spell(effect=0x1E, power=32, id=0x99)
        p = porter({1: [[PS.UNIQUE_FUNC, 0, 0, 0]]}, impl, {"WALK_COUNT"})
        run(p, mine, row(1, "WALK_COUNT"), mine)
        self.assertEqual(PS.effect_rules, {})                  # the PR's own 32
        run(p, mine, row(1, "WALK_COUNT"), spell(effect=0x1E, power=48, id=0x99))
        self.assertEqual(PS.plugin_rules({}), [{"ability_id": 154, "amount": {"steps": 48}}])

    def test_double_against_humans(self):
        p = porter({1: [[2, 0, 0, 0]]})
        run(p, spell(power=6), row(1), spell(effect=PS.HUMANS_EFFECT, power=6, id=0x55))
        self.assertEqual(PS.plugin_rules({}), [{"ability_id": 124, "times": {"humans": 2}}])

    def test_rockets_and_healing_that_defense_cuts(self):
        p = porter({1: [[33, 2, 3, 2]], 2: [[1, 2, 2, 0]]})
        share = spell(effect=PS.RANDOM_HITS_EFFECT, flags3=0x80, power=8, id=0xCD)
        run(p, share, row(1, sv="8"), share)
        self.assertEqual(PS.plugin_rules({}), [{"ability_id": 342, "hits": {"base": 8, "random": True}}])
        PS.effect_rules.clear()
        t = spell(flags3=0x01, power=100, flags1=0x20, id=0x7C)
        run(p, t, row(2, sv="100"), t)
        self.assertEqual(PS.effect_rules, {})                  # "ignores defense": as the PR heals
        run(p, t, row(2, sv="100"), spell(flags3=0x01, power=100, id=0x7C))
        self.assertEqual(PS.plugin_rules({}), [{"ability_id": 195, "times": {"defended": True}}])


class Fractions(unittest.TestCase):
    def test_damage_in_percent(self):
        self.assertEqual(PS.fraction_func(33, 8), [33, 2, 2, 50])      # Demi
        self.assertEqual(PS.fraction_func(33, 15), [33, 2, 2, 94])     # W Wind
        self.assertEqual(PS.fraction_func(33, 16), [33, 2, 2, 100])

    def test_revives_as_vanilla_writes_them(self):
        self.assertEqual(PS.fraction_func(34, 2), [34, 2, 5, 8])       # Life
        self.assertEqual(PS.fraction_func(34, 4), [34, 2, 5, 4])       # vanilla Phoenix
        self.assertEqual(PS.fraction_func(34, 16), [34, 2, 4, 100])    # Life 2, a mod's Phoenix

    def test_phoenix_full_revive(self):
        p = porter({1: [[12, 428, 0, 0], [34, 2, 5, 4]]})
        t, b = spell(flags3=0xA5, power=4), spell(flags3=0xE5, power=16)
        new, funcs = run(p, t, row(1, sv="4"), b)
        self.assertEqual(funcs, [[12, 428, 0, 0], [34, 2, 4, 100]])
        self.assertEqual(new["standard_value"], "16")

    def test_fraction_on_a_plain_template(self):
        p = porter({1: [[3, 1, 0, 0], [9, 16, 0, 0]]})                # Aero + Sap
        t, b = spell(flags3=0x20, power=37), spell(effect=0x30, flags3=0x90, power=8)   # a mod's Air Blast
        new, funcs = run(p, t, row(1, sv="37"), b)
        self.assertEqual(funcs, [[33, 2, 2, 50], [9, 16, 0, 0]])
        self.assertEqual(new["standard_value"], "8")


class MpBit(unittest.TestCase):
    def test_hp_damage_becomes_mp(self):
        p = porter({1: [[3, 1, 0, 0]]})
        new, funcs = run(p, spell(power=20), row(1, sv="20"), spell(flags2=0x80, power=5))    # a mod's Purge
        self.assertEqual(funcs, [[3, 2, 0, 0]])

    def test_drain_and_heal(self):
        p = porter({1: [[69, 1, 0, 0], [13, 1, 100, 2]], 2: [[1, 2, 2, 0], [12, 7, 0, 0]]})
        _, funcs = run(p, spell(), row(1), spell(flags2=0x80))         # a mod's Leech without its effect
        self.assertEqual(funcs[0], [69, 2, 0, 0])
        _, funcs = run(p, spell(flags3=0x01), row(2), spell(flags2=0x80, flags3=0x01))
        self.assertEqual(funcs[0], [1, 2, 3, 0])

    def test_mp_back_to_hp(self):
        p = porter({1: [[3, 2, 0, 0]]})
        _, funcs = run(p, spell(flags2=0x80), row(1), spell())
        self.assertEqual(funcs, [[3, 1, 0, 0]])


class Programs(unittest.TestCase):
    IMPL = {0x1A: {"prog": "FixedDamage", "data": ("0", "0", "0"), "boss": "0"},
            0x1F: {"prog": "DISCHORD", "data": ("0", "0", "0"), "boss": "1"},
            0x36: {"prog": "DRAGON", "data": ("power", "12", "0"), "boss": "0"}}
    PROGS = {"FixedDamage", "DISCHORD", "DRAGON", "LEVEL4", "SM_RAGNAROK", "BAKU"}

    def test_level_program_leaves_with_the_level_flag(self):
        p = porter({1: [[3, 1, 0, 0]]}, self.IMPL, self.PROGS)
        t, b = spell(flags3=0x40, power=66), spell(flags3=0x20, power=48)      # L.4 Flare -> a mod's Black Omen
        new, funcs = run(p, t, row(1, "LEVEL4", "66"), b)
        self.assertEqual(new["process_prog"], "None")
        self.assertEqual(funcs, [[3, 1, 0, 0]])

    def test_dischord_and_its_boss_immunity_leave(self):
        p = porter({1: [[23, 0, 0, 0], [10, 2017, 0, 0]]}, self.IMPL, self.PROGS)
        new, funcs = run(p, spell(effect=0x1F), row(1, "DISCHORD", boss="1"), spell())   # a mod's Discord
        self.assertEqual((new["process_prog"], new["invalid_boss"]), ("None", "0"))
        self.assertEqual(funcs, [[10, 2017, 0, 0]])

    def test_ragnarok_fixed_damage(self):
        p = porter({1: [[23, 0, 0, 0]]}, self.IMPL, self.PROGS, fixed={0x1A: 50})
        t, b = spell(effect=0x12), spell(effect=0x1A, power=200)
        new, funcs = run(p, t, row(1, "SM_RAGNAROK"), b)
        self.assertEqual((new["process_prog"], new["standard_value"]), ("FixedDamage", "10"))
        self.assertEqual(funcs, [[23, 0, 0, 0]])

    def test_fixed_damage_on_a_group_is_the_plugins(self):
        p = porter({1: [[3, 1, 0, 0]]}, self.IMPL, self.PROGS, fixed={0x1A: 50})
        t, b = spell(power=60), spell(id=159, effect=0x1A, power=200, targets=0x6E)     # a mod's ability 160
        new, funcs = run(p, t, row(1, sv="60"), b)
        self.assertEqual((new["process_prog"], new["standard_value"]), ("None", "200"))
        self.assertEqual(funcs, [[3, 1, 0, 0]])
        self.assertEqual(PS.effect_rules, {160: {"amount": {"fixed": 10000}}})
        self.assertEqual(PS.plugin_rules({160: [400]}), [{"ability_id": 160, "amount": {"fixed": 10000}},
                                                         {"ability_id": 400, "amount": {"fixed": 10000}}])

    def test_fixed_damage_keeps_its_statuses_and_drops_the_templates_program(self):
        p = porter({1: [[23, 0, 0, 0], [9, 16, 0, 0]]}, self.IMPL, self.PROGS, fixed={0x1A: 50})
        t, b = spell(effect=0x1F), spell(id=159, effect=0x1A, power=200, targets=0x6E)
        new, funcs = run(p, t, row(1, "DISCHORD", boss="1"), b)
        self.assertEqual(new["process_prog"], "None")
        self.assertEqual(funcs, [[3, 1, 0, 0], [9, 16, 0, 0]])

    def test_fixed_damage_not_whole_thousands_is_the_plugins(self):
        p = porter({1: [[23, 0, 0, 0]]}, self.IMPL, self.PROGS, fixed={0x1A: 50})
        new, funcs = run(p, spell(effect=0x1A, power=1), row(1, "FixedDamage", "1"), spell(id=143, effect=0x1A, power=25))
        self.assertEqual((new["process_prog"], funcs), ("None", [[3, 1, 0, 0]]))
        self.assertEqual(PS.effect_rules, {144: {"amount": {"fixed": 1250}}})

    def test_a_set_amount_nobody_knows_is_a_miss(self):
        p = porter({1: [[3, 1, 0, 0]]}, self.IMPL, self.PROGS)
        run(p, spell(power=60), row(1), spell(id=159, effect=0x1A, power=200, targets=0x6E))
        self.assertEqual(PS.effect_rules, {})
        self.assertEqual([k for k in port_misses.REC.unknown], [("spells", "test: a set amount on more than one target")])

    def test_same_effect_keeps_the_program(self):
        p = porter({1: [[23, 0, 0, 0]]}, self.IMPL, self.PROGS, fixed={0x1A: 50})
        new, _ = run(p, spell(effect=0x1A, power=1), row(1, "FixedDamage", "1"), spell(effect=0x1A, power=20))
        self.assertEqual((new["process_prog"], new["standard_value"]), ("FixedDamage", "1"))   # Blow Fish: 1000

    def test_level_flag_beside_an_effect_keeps_the_program(self):
        p = porter({1: [[23, 0, 0, 0]]}, self.IMPL, self.PROGS | {"GOLEM"})
        t, b = spell(effect=0x11, flags3=0x20), spell(effect=0x11, flags3=0x60)   # a mod's Golem
        new, funcs = run(p, t, row(1, "GOLEM"), b)
        self.assertEqual(new["process_prog"], "GOLEM")
        self.assertEqual(funcs, [[23, 0, 0, 0]])

    def test_new_effect_program_with_power(self):
        p = porter({1: [[9, 12, 0, 0]]}, self.IMPL, self.PROGS)
        new, funcs = run(p, spell(effect=0x0E), row(1), spell(effect=0x36, flags2=0x80, power=25))   # Bedevil
        self.assertEqual((new["process_prog"], new["data_a"], new["data_b"]), ("DRAGON", "25", "12"))
        self.assertEqual(funcs, [[23, 0, 0, 0], [9, 12, 0, 0]])

    def test_tapir_heals_mp_without_baku(self):
        p = porter({1: [[23, 0, 0, 0], [12, 2012, 0, 0]]}, self.IMPL, self.PROGS)
        t, b = spell(effect=0x17, flags3=0x25), spell(flags2=0x80, flags3=0x25, power=2)
        new, funcs = run(p, t, row(1, "BAKU", "9999"), b)
        self.assertEqual(new["process_prog"], "None")
        self.assertEqual(funcs, [[1, 2, 3, 0], [12, 2012, 0, 0]])
        self.assertEqual(new["standard_value"], "2")


class XZone(unittest.TestCase):
    def test_death_without_x_zone(self):
        p = porter({1: [[9, 68, 0, 0]]})
        _, funcs = run(p, spell(effect=0x23), row(1), spell())        # a mod's Snare
        self.assertEqual(funcs, [[9, 5, 0, 0]])


@unittest.skipUnless(HAVE_DATA, "needs the US ROM and the PR's vanilla tables")
class Vanilla(unittest.TestCase):
    def test_power_tokens(self):
        self.assertEqual(PS.power_token("data_a", "25", 25), "power")
        self.assertEqual(PS.power_token("data_b", "12", 49), "power/4")
        self.assertEqual(PS.power_token("data_b", "12", 0), "12")
        self.assertEqual(PS.power_value("power/4", 25), "6")   # Leech, Bedevil
        self.assertEqual(PS.power_value("power/4", 75), "18")  # a mod's Empowerer
        self.assertEqual(PS.power_value("3", 75), "3")

    def test_learned_programs(self):
        import ff6snes as S
        impl, progs = PS.effect_programs(S.spells(S.Rom(P.VANILLA_ROM)), P.Table("ability"))
        self.assertEqual(impl[0x1A]["prog"], "FixedDamage")
        self.assertEqual(impl[0x1F]["boss"], "1")
        # Empowerer: HP drain at the power, then MP at power / 4 (C2/421B; vanilla 49 -> data_b 12)
        self.assertEqual(impl[0x36]["data"][:2], ("power", "power/4"))
        for e, v in impl.items():
            if e != 0x36:
                self.assertNotIn("power/4", v["data"], hex(e))
        self.assertIn("LEVEL4", progs)
        self.assertNotIn("CHAKRA", {v["prog"] for e, v in impl.items() if e == 0xFF})


if __name__ == "__main__":
    unittest.main()
