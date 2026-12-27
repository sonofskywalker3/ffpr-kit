"""port_special_looks: a monster's special attack hits with the game's effect that is its animation, in its palette's colors."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import prdata as P  # noqa: E402

CLAW, WHITE_HIT = 0x08, 0x00     # two of the original numbers
BOSS = 306                       # a monster the remaster gives no special


@unittest.skipUnless(P.VANILLA_ROM and os.path.exists(P.VANILLA_ROM), "needs the original game's ROM")
class Specials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import ff6snes
        import port_special_looks as L
        import port_specials
        cls.L, cls.rom = L, bytes(ff6snes.rom_bytes(P.VANILLA_ROM))
        cls.own = port_specials.pr_specials()
        cls.assets = L.original(L.Specials(cls.rom), cls.own)
        cls.table = P.Table("battle_effect_asset").rows

    def looks(self, rom, **how):
        return self.L.Looks(self.L.Specials(rom, **how), self.L.Specials(self.rom), self.assets, self.table, set(self.own))

    def changed(self, monster=None, number=None, record=None):
        """The original ROM with a monster's number, or bytes of a number's record, changed."""
        rom = bytearray(self.rom)
        if monster is not None:
            rom[self.L.MONSTERS + monster] = number
        else:
            for k, value in record.items():
                rom[self.L.RECORDS + 8 * number + k] = value
        return bytes(rom)

    def name(self, looks, monster):
        return self.table[looks.effects[monster]]["asset_name"]

    def test_the_original_game_keeps_its_hits(self):
        looks = self.looks(self.rom)
        self.assertEqual({m for m, e in looks.effects.items() if e is not None and m in self.own}, set())
        self.assertFalse(looks.rows)

    def test_another_number_brings_its_effect(self):
        monster = next(m for m in sorted(self.own) if self.rom[self.L.MONSTERS + m] == WHITE_HIT)
        self.assertEqual(self.name(self.looks(self.changed(monster, CLAW)), monster), "ef_ff6_hitclawred")
        self.assertEqual(self.name(self.looks(self.changed(BOSS, CLAW)), BOSS), "ef_ff6_hitclawred")

    def test_another_palette_is_the_same_effect_in_its_colors(self):
        rom = self.changed(number=CLAW, record={4: 0x30})
        looks, monsters = self.looks(rom), [m for m in self.own if self.rom[self.L.MONSTERS + m] == CLAW]
        self.assertEqual({looks.effects[m] for m in monsters}, {self.L.EFFECT_ROWS})
        self.assertEqual(looks.rows[self.L.EFFECT_ROWS]["asset_name"], "ef_ff6_hitclawred")
        self.assertIn("ramp", looks.looks[self.L.EFFECT_ROWS]["layers"]["*"])

    def test_an_animation_the_original_specials_lack(self):
        rom = self.changed(number=CLAW, record={3: 0x4D})
        monster = next(m for m in sorted(self.own) if self.rom[self.L.MONSTERS + m] == CLAW)
        looks = self.looks(rom)
        self.assertIsNone(looks.effects[monster])
        self.assertIn(monster, looks.unknown[0x4D])
        self.assertEqual(self.looks(rom, likes={0x4D: None}).effects[monster], self.L.NONE)
        self.assertEqual(self.name(self.looks(rom, likes={0x4D: "ef_ff6_hitwhite"}), monster), "ef_ff6_hitwhite")

    def test_a_monster_past_the_table_brings_its_record(self):
        record = self.rom[self.L.RECORDS + 8 * CLAW:self.L.RECORDS + 8 * CLAW + 8]
        self.assertEqual(self.name(self.looks(self.rom, extra={600: record}), 600), "ef_ff6_hitclawred")


if __name__ == "__main__":
    unittest.main()
