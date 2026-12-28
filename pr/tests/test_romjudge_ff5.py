"""The ROM judge's FF V (tools/romjudge/ff5.py, rows_ff5.py, attacks_ff5.py): the plain game's own battle code, run, against
numbers known from its formulas; a port's rows judged by it. Needs the English ROM, the PR's tables and the .NET SDK.

    python -m unittest tests.test_romjudge_ff5 -v
"""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import ff5_idmap as M5  # noqa: E402
import ff5snes as F5  # noqa: E402
from prkit import games, weapon_procs as WP  # noqa: E402

VANILLA = games.get("ff5").vanilla
MASTER = os.path.join("master", "Assets", "GameAssets", "Serial", "Data", "Master")
READY = os.path.exists(F5.vanilla_rom_path()) and os.path.exists(os.path.join(VANILLA, MASTER, "weapon.csv")) and shutil.which("dotnet")
if READY:
    from audit import ff5 as audit_ff5
    from audit.model import Port
    from romjudge import attacks_ff5 as A
    from romjudge.rows_ff5 import Rows
    from romjudge.ff5 import ALWAYS, FIGHT, GIL_TOSS, ITEM, NOTHING_WORN, THROW, Attack, Game, Unit, plain_rom

CURE, FIRE, DEMI = 0x12, 0x24, 0x3C
KNIFE, DAGGER, GUARDIAN, BROAD_SWORD, DOUBLE_LANCE, SPEAR, FIRE_ROD, BRAVE_BLADE, CHICKEN_KNIFE = 0x02, 0x03, 0x07, 0x10, 0x1E, 0x18, 0x32, 0x61, 0x63
STAFF, SHIELD = 0x39, 0xCE                   # (the Mythril Staff and the Cursed Shield, which the game never gives)
GOBLIN = 0


def dice(level, stat):
    return level * stat // 128 + 2


@unittest.skipUnless(READY, "needs the English ROM, the PR's tables and .NET")
class Formulas(unittest.TestCase):
    """What the ROM's code gives, against the plain game's known formulas."""
    @classmethod
    def setUpClass(cls):
        cls.game = Game(plain_rom(), "the plain game")

    def test_blows_and_spells(self):
        by = Unit(worn=NOTHING_WORN, level=30, strength=40, agility=40, vitality=40, magic=40)
        armed = lambda i: Unit(worn=(i, *NOTHING_WORN[1:]), level=30, strength=40, agility=40, vitality=40, magic=40)     # noqa: E731
        foe = Unit(level=30, defense=0, mdef=0)
        fire, three, tough, demi, cure, knife, defended, thrown, gil, rod = self.game.attacks([
            Attack(by, foe, spell=FIRE), Attack(by, foe, spell=FIRE, targets=3), Attack(by, Unit(level=30, mdef=5), spell=FIRE),
            Attack(by, Unit(hp=3000), spell=DEMI), Attack(by, Unit(worn=NOTHING_WORN, hp=100), spell=CURE), Attack(armed(KNIFE), foe, command=FIGHT),
            Attack(armed(KNIFE), Unit(defense=5), command=FIGHT), Attack(by, foe, spell=KNIFE, command=THROW),
            Attack(by, foe, command=GIL_TOSS, gil=60000), Attack(armed(FIRE_ROD), foe, command=ITEM)])
        power, m = self.game.record("attacks", FIRE)[6], 30 * 40 // 256 + 4
        self.assertEqual(fire.damage, (power * m, power * m + power // 8 * m))           # power to 9/8 of it, times M
        self.assertEqual(three.damage, (power // 2 * m, (power + power // 8) // 2 * m))
        self.assertEqual(tough.damage, tuple(n - 5 * m for n in fire.damage))
        self.assertEqual((demi.damage, demi.heal), ((1500, 1500), None))
        self.assertEqual((cure.damage, cure.heal[0] > 0), (None, True))
        power, m = self.game.record("weapons", KNIFE)[7], dice(30, 40) + (30 * 40 & 0xFF) // 128     # (a knife: the low byte alone of Level x Agility)
        self.assertEqual(knife.damage, (power * m, (power + 3) * m))
        self.assertEqual(defended.damage, tuple(n - 5 * m for n in knife.damage))
        self.assertEqual(thrown.damage[0] > knife.damage[1], True)
        self.assertGreater(gil.damage[0], 0)
        power = self.game.record("attacks", self.game.record("weapons", FIRE_ROD)[6] & 0x7F)[6]                 # (its item magic, on its way out)
        self.assertEqual(rod.damage[0] // power, 30 * (40 + F5.gear_stats(self.game.record("weapons", FIRE_ROD)[3])["magic"]) // 256 + 4)

    def test_what_a_piece_of_gear_adds(self):
        table = self.game.data[0x112880:0x112890]
        self.assertEqual([b - 256 if b > 127 else b for b in table], [n for pair in F5.GEAR_BONUS for n in pair])

    def test_a_table_a_hack_reads_elsewhere(self):
        """A hack's jump in place of a table's read is followed to the read behind it."""
        rom, free = bytearray(plain_rom()), 0x2F0000
        rom.extend(b"\xFF" * (0x300000 - len(rom)))
        at = self.game.at["attacks"]
        rom[free:free + 8] = rom[at:at + 4] + bytes([0x5C]) + (0xC00000 | at + 4).to_bytes(3, "little")
        rom[free + 1:free + 4] = (0xC00000 | free + 0x100).to_bytes(3, "little")
        rom[at:at + 4] = bytes([0x5C]) + (0xC00000 | free).to_bytes(3, "little")
        self.assertEqual(Game(bytes(rom)).tables["attacks"], free + 0x100)


@unittest.skipUnless(READY, "needs the English ROM, the PR's tables and .NET")
class Ports(unittest.TestCase):
    def port(self, combat=None, extra=None, **tables):
        """A port that changes these rows: {table: {id: {column: value}}}, and its battle data."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        master = os.path.join(folder, "port", MASTER)
        os.makedirs(master)
        for name, rows in tables.items():
            with open(os.path.join(VANILLA, MASTER, name + ".csv"), encoding="utf-8-sig", newline="") as f:
                own = {int(r["id"]): r for r in csv.DictReader(f)}
            with open(os.path.join(master, name + ".csv"), "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, list(next(iter(own.values()))))
                w.writeheader()
                w.writerows({**own.get(i, {}), **{k: str(v) for k, v in columns.items()}} for i, columns in rows.items())
        if combat is not None:
            with open(os.path.join(folder, "port", "combat.json"), "w", encoding="utf-8") as f:
                json.dump(combat, f)
        if extra is not None:
            path = os.path.join(folder, "port", WP.GROUP, WP.ASSET + ".json")
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(extra, f)
        return Port(folder, VANILLA)

    def judge(self, change=(), only=(), **port):
        """{(kind, id): Verdict} of a mod whose ROM has these bytes ({offset: bytes}) and whose port is self.port(...)."""
        rom = bytearray(plain_rom())
        for at, data in dict(change).items():
            rom[at:at + len(data)] = data
        return {(v.kind, v.id): v for v in A.compare(bytes(rom), self.port(**port), only=set(only) or None)}

    @classmethod
    def setUpClass(cls):
        cls.idm, cls.game = M5.load(), Game(plain_rom())

    def at(self, table, i, field):
        return self.game.tables[table] + {"weapons": 12, "monsters": 32, "attacks": 8}[table] * i + field

    def test_the_plain_game_passes(self):
        got = self.judge()
        self.assertEqual({k: v.text for k, v in got.items() if v.what in ("differs", "unknown")}, {})
        self.assertEqual(got["weapon", KNIFE].what, "same")
        self.assertEqual(got["weapon", DOUBLE_LANCE].what, "remaster")       # a second blow there, a command here

    def test_a_number_the_port_lacks_or_has_wrong(self):
        knife, sword, goblin = self.idm.item(KNIFE)[1], self.idm.item(BROAD_SWORD)[1], self.idm.monster(GOBLIN)
        power = self.game.record("weapons", KNIFE)[7]
        got = self.judge({self.at("weapons", KNIFE, 7): bytes([2 * power]), self.at("weapons", BROAD_SWORD, 7): b"\x50",
                          self.at("attacks", FIRE, 6): b"\x30"},
                         [("weapon", KNIFE), ("weapon", BROAD_SWORD), ("weapon", DAGGER), ("spell", FIRE), ("monster", GOBLIN)],
                         weapon={knife: {"attack": 2 * power}, sword: {"attack": 0x28}}, monster={goblin: {"attack": 99}})
        self.assertEqual({k: v.what for k, v in got.items()},
                         {("weapon", KNIFE): "same", ("weapon", BROAD_SWORD): "differs", ("weapon", DAGGER): "same", ("spell", FIRE): "differs",
                          ("monster", GOBLIN): "differs"})
        self.assertLess(got["weapon", BROAD_SWORD].ratio, 0.6)
        self.assertEqual(got["weapon", BROAD_SWORD].why, {"power": (0x50, 0x28)})
        self.assertIn("power 80 is 40", got["weapon", BROAD_SWORD].text)

    def test_what_the_plugin_is_asked_for_counts(self):
        """Escapes that count otherwise, and an item's special the mod took away: the port has them right with its rules."""
        code = {F5.ESCAPES["chicken_knife"][0]: b"\xA9\xFF\xEA", F5.ESCAPES["brave_blade"][0]: b"\xEA\xEA\xEA",
                self.at("weapons", GUARDIAN, 5): b"\x04"}
        names = [("weapon", i) for i in (CHICKEN_KNIFE, BRAVE_BLADE, GUARDIAN)]
        self.assertEqual({v.what for v in self.judge(code, names).values()}, {"differs"})
        rules = {"escapes": {"chicken_knife": 255, "brave_blade": 0}, "plain": [self.idm.item_content(GUARDIAN)]}
        self.assertLessEqual({v.what for v in self.judge(code, names, combat={"weapon_rules": rules}).values()}, {"same", "remaster"})

    def test_a_weapons_spell(self):
        """A spell on a weapon's hits is in the battle data, not in its row."""
        dagger = self.idm.item(DAGGER)[1]
        was, kind, percent = self.game.record("weapons", DAGGER), 0x38, 50
        change = {self.at("weapons", DAGGER, 5): bytes([was[5] | F5.CASTS, F5.NO_USE, was[7], kind, 100, percent, FIRE])}
        lacks = self.judge(change, [("weapon", DAGGER)])["weapon", DAGGER]
        self.assertEqual((lacks.what, lacks.why["spell"][0]), ("differs", FIRE))
        extra = WP.load(VANILLA)
        with open(os.path.join(HERE, "..", "data", "ff5_names.json"), encoding="utf-8") as f:
            routine = json.load(f)["progs"][str(kind)]
        for e in extra["weapon_prog_list"]:
            if e["weapon_id"] == dagger:
                e.update(weapon_prog=routine, data_a=100)
        extra["add_ability_weapon"].append({"weapon_id": dagger, "ability_id": self.idm.spell(FIRE), "ability_per": percent})
        got = self.judge(change, [("weapon", DAGGER)], extra=extra, weapon={dagger: {"accuracy_rate": 100}})["weapon", DAGGER]
        self.assertEqual((got.what, got.text), ("same", ""))

    def test_gear_the_port_gave_a_row(self):
        """What the plain remaster has no row for is judged by the row the port added, which its name's key says."""
        port = Port(tempfile.gettempdir(), VANILLA)
        weapons, armor, contents = (port.vanilla_table(t) for t in ("weapon", "armor", "content"))
        staff, shield = {**weapons[self.idm.item(BROAD_SWORD)[1]], "id": 900, "attack": 19, "accuracy_rate": 95, "critical_rate": 0}, armor[15]
        rows = {"weapon": {900: staff},
                "content": {9000 + i: {**contents[1], "id": 9000 + i, "mes_id_name": f"MSG_ITEM_NAME_PRKIT_{i:02X}", "type_id": kind, "type_value": 900}
                            for i, kind in ((STAFF, 2), (SHIELD, 3))}}
        only = [("weapon", STAFF), ("armor", SHIELD)]
        shields = [{900: {**shield, "id": 900, "defense": 15, "ability_defense": 5, "evasion_rate": 1, "ability_evasion_rate": 10, "resistance_condition": n}}
                   for n in (shield["resistance_condition"], 0)]
        got = self.judge(only=only, armor=shields[0], **rows)
        self.assertEqual({k: v.what for k, v in got.items()}, dict.fromkeys(only, "differs"))         # no routine; a Genji Shield's own
        extra = WP.load(VANILLA)
        with open(os.path.join(HERE, "..", "data", "ff5_names.json"), encoding="utf-8") as f:
            routine = json.load(f)["progs"][str(0x34)]
        extra["weapon_prog_list"].append({"weapon_id": 900, "weapon_prog": routine, "weak_category": 1, "data_a": 95, "data_b": 0, "data_c": 0})
        got = self.judge(only=only, armor=shields[1], extra=extra, **rows)
        self.assertEqual({k: (v.what, v.text) for k, v in got.items()}, dict.fromkeys(only, ("same", "")))
        self.assertEqual(self.judge(only=only)["weapon", STAFF][3:5], ("none", "the port has no row for it"))

    def test_two_spells_of_one_name(self):
        """A copy of a spell's row is that spell, not another one of the same name (Entangle: a sure one, and one of 75%)."""
        sure, chancy = self.idm.spell(0x7F), self.idm.spell(0xBC)
        rows, contents = (Port(tempfile.gettempdir(), VANILLA).vanilla_table(t) for t in ("ability", "content"))
        named = contents[self.idm.content(("ability", chancy))]
        self.assertEqual(named["mes_id_name"], contents[self.idm.content(("ability", sure))]["mes_id_name"])
        port = self.port(ability={9000 + n: {**rows[like], "id": 9000 + n} for n, like in enumerate((sure, chancy))},
                         content={90000 + n: {**named, "id": 90000 + n, "type_value": 9000 + n} for n in range(2)})
        got = Rows(port, F5.Game(plain_rom()))
        self.assertEqual([got.spell_of(9000), got.spell_of(9001)], [0x7F, 0xBC])

    def test_the_audit(self):
        run = audit_ff5.damage(lambda port: None, F5.vanilla_rom_path)
        self.assertEqual([f["key"] for f in run(self.port())], ["damage/no-rom/mod"])


if __name__ == "__main__":
    unittest.main()
