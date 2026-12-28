"""FF V's monster scripts for the kit's SNES AI host (tools/ff5_ai.py), and the dialect that runs them against the ROM's own
code (tools/romjudge/ai_ff5.py; docs/ff5-monster-ai.md). The ROM's part needs the English ROM and the .NET SDK.

    python -m unittest tests.test_ff5_ai -v
"""
import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import ff5_ai as A  # noqa: E402
import ff5snes as F5  # noqa: E402

ROM = os.path.exists(F5.vanilla_rom_path())
JUDGE = ROM and shutil.which("dotnet")


class Bytes(unittest.TestCase):
    def test_a_script_as_the_battle_copies_it(self):
        raw = bytes.fromhex("00FE 8081FE" "0100 0001 FE AAFF" "0E000000FE 24FE" "00FF" "77")
        turns, reacts = A.script(raw, 0)
        self.assertEqual([(c.hex(), a.hex()) for c, a in turns], [("00fe", "8081fe"), ("01000001fe", "aaff")])
        self.assertEqual([(c.hex(), a.hex()) for c, a in reacts], [("0e000000fe", "24fe")])
        self.assertEqual(A.conditions(bytes.fromhex("010D0004040000FE")), [b"\x01\x0d\0\x04", b"\x04\0\0\xfe"])

    def test_actions_longer_than_their_place(self):
        long, short = bytes(range(1, 71)) + b"\xfe", b"\x80\x81\xff"
        self.assertEqual(A._held([(b"\0\xfe", long), (b"\0\xfe", short)]), [(b"\0\xfe", long[:64] + short), (b"\0\xfe", short)])
        self.assertFalse(A.overrun([(bytes(16) + b"\xfe", long)]))
        self.assertTrue(A.overrun([(bytes(17) + b"\xfe", short)]))

    def test_commands(self):
        got = A.commands(bytes.fromhex("80 FDF30500 FD241225 FDF702F08081 FF"))
        self.assertEqual([k for k, _ in got], ["attack", 0xF3, "one of", 0xF7, "attack", "attack"])
        self.assertEqual(list(A.attacks(got)), [0x80, 0x24, 0x12, 0x25, 0x80, 0x81])


@unittest.skipUnless(ROM, "needs the English ROM")
class ThePlainGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import ff5_idmap as M5
        cls.game = F5.Game.load()
        cls.pkg, cls.kept, cls.lost = A.package(cls.game, cls.game, M5.load(), {})

    def test_what_runs_and_what_keeps_the_games_script(self):
        d = self.pkg["dialect"]
        self.assertEqual((len(d["scripts"]), self.lost, self.pkg["mended"]), (353, {}, []))
        self.assertEqual(sorted(self.kept), sorted(A.KEPT))
        self.assertTrue(all(self.kept.values()))
        self.assertEqual(sorted(d["run"]), sorted({int(p) for p, s in d["monsters"].items() if str(s) in d["scripts"]}))

    def test_every_attack_of_a_script_has_an_ability(self):
        d = self.pkg["dialect"]
        for m, s in d["scripts"].items():
            for part, sets in s.items():
                for k, (_c, acts) in enumerate(sets):
                    for a in A.attacks(A.commands(bytes.fromhex(acts))):
                        self.assertTrue(str(a) in d["attacks"] or a == A.SPECIALTY and m in d["special"] or f"{part}{k}:{a}" in d["own"].get(m, {}),
                                        f"monster {m} {part}{k}: {a:02X}")


@unittest.skipUnless(JUDGE, "needs the English ROM and .NET")
class AgainstTheRom(unittest.TestCase):
    def test_the_dialect_plays_as_the_roms_code_does(self):
        from romjudge import ai_ff5
        code, text = ai_ff5.run(each=1, seed=11)
        self.assertEqual(code, 0, text[-3000:])


if __name__ == "__main__":
    unittest.main()
