"""tools/port_specials.py: which ability carries a mod's monster special."""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import port_specials as SP  # noqa: E402

HIT, POISON = 0x40, 0x42


class Plan(unittest.TestCase):
    def plan(self, moved):
        """Monster 2's special (ability 602, its own) changes from HIT to POISON in the mod, 1's stays"""
        def enemies(rom):
            return [types.SimpleNamespace(raw=bytes(31) + bytes([POISON if rom is mod and e == 2 else HIT])) for e in range(3)]
        van, mod = (types.SimpleNamespace(table=lambda *a: [b""] * 3) for _ in range(2))
        with mock.patch.object(SP, "pr_specials", return_value={1: 601, 2: 602}), \
                mock.patch.object(SP, "moved_bosses", return_value=moved), mock.patch.object(SP, "ROM_BITS", set()), \
                mock.patch.object(SP.S, "enemies", enemies), mock.patch.object(SP.S, "blank_enemy", return_value=False), \
                mock.patch.object(SP.S, "layout", return_value=()), mock.patch.object(SP.S, "decode_name", return_value="Poison"):
            return SP.plan(van, mod)

    def test_a_special_of_one_monster_is_rebuilt_in_place(self):
        owner, writes = self.plan(set())
        self.assertEqual(owner, {1: 601, 2: 602})
        self.assertEqual(writes, {602: (602, POISON, [2])})

    def test_a_boss_at_a_new_number_keeps_the_special_its_script_names(self):
        owner, writes = self.plan({2})
        self.assertEqual(owner, {1: 601, 2: SP.COPY_BASE})
        self.assertEqual(writes, {SP.COPY_BASE: (602, POISON, [2])})

    def test_a_look_alone_moves_nobody_elses_special(self):
        """Monsters 1, 2 and 3 share an ability and keep the byte; 2 hits with another effect."""
        def enemies(rom):
            return [types.SimpleNamespace(raw=bytes(31) + bytes([HIT])) for _ in range(4)]
        van, mod = (types.SimpleNamespace(table=lambda *a: [b""] * 4) for _ in range(2))
        for looks, owner, writes in (
                ({2: 9}, {1: 601, 2: SP.COPY_BASE, 3: 601}, {SP.COPY_BASE: (601, HIT, [2])}),
                ({1: 9, 2: 9, 3: 9}, {1: 601, 2: 601, 3: 601}, {601: (601, HIT, [1, 2, 3])}),
                ({}, {1: 601, 2: 601, 3: 601}, {})):
            with mock.patch.object(SP, "pr_specials", return_value={1: 601, 2: 601, 3: 601}), \
                    mock.patch.object(SP, "moved_bosses", return_value=set()), mock.patch.object(SP, "ROM_BITS", set()), \
                    mock.patch.object(SP.port_special_looks, "effect_of", lambda rom, e: looks.get(e)), \
                    mock.patch.object(SP.S, "enemies", enemies), mock.patch.object(SP.S, "blank_enemy", return_value=False), \
                    mock.patch.object(SP.S, "layout", return_value=()), mock.patch.object(SP.S, "decode_name", return_value="Hit"):
                SP._PLANS.clear()
                self.assertEqual(SP.plan(van, mod), (owner, writes))
                self.assertTrue(all(SP.look_only(enemies(van), a, byte, who) for a, (_, byte, who) in writes.items()))

    def test_a_special_the_pr_lacks_is_built_on_the_commonest_one(self):
        self.assertEqual(SP.plain_special({601: [1, 4], 602: [2], 603: [5, 6]}), 601)
        with mock.patch.object(SP, "pr_specials", return_value={1: 601, 2: 602, 3: 602}):
            self.assertEqual(SP.plain_special(), 602)


if __name__ == "__main__":
    unittest.main()
