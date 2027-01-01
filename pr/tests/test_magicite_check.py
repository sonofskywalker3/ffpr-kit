"""tools/magicite_check.py: a Magicite folder's packages, scripts, tables, texts and pictures, and two folders shipping one file.

    pr/.venv/Scripts/python -m unittest tests.test_magicite_check -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import magicite_check as M  # noqa: E402

PKG = "map_20071/Assets/GameAssets/Serial/Res/Map/Map_20071"


def write(root, rel, data):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def package(*scripts, maps=("Map_20071_1",)):
    return {"name": "Map_20071", "asset_group_name": "map_20071", "texture": [],
            "map": [{"name": m, "tilemap": f"{m}/tilemap", "collision": f"{m}/collision", "entity_default": f"{m}/entity_default",
                     "entity": [], "script": [{"name": s, "asset": f"{m}/{s}"} for s in scripts], "route_instruction": []}
                    for m in maps]}


class MagiciteCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="magicite_check_")
        self.game = os.path.join(self.tmp, "vanilla")
        # the game's map: its package lists sc_map_20071_1, with its tilemap, collision and entity layer
        write(self.game, f"{PKG}/package.json", package("sc_map_20071_1"))
        for a in ("tilemap", "collision", "entity_default", "sc_map_20071_1"):
            write(self.game, f"{PKG}/Map_20071_1/{a}.json", {})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def folder(self, name):
        return os.path.join(self.tmp, name)

    def run_check(self, *folders):
        return M.check([self.folder(f) for f in folders], vanilla=self.game).errors

    def test_a_good_folder(self):
        write(self.folder("Mod"), f"{PKG}/package.json", package("sc_map_20071_1", "sc_mod_1"))
        write(self.folder("Mod"), f"{PKG}/Map_20071_1/sc_mod_1.json", {"Mnemonics": []})
        write(self.folder("Mod"), "master/Assets/GameAssets/Serial/Data/Master/item.csv", "id,name\n1,a\n2,b\n")
        write(self.folder("Mod"), "message/Assets/GameAssets/Serial/Data/Message/system_en.txt", "K_1\tone\nK_2\ttwo\n")
        write(self.folder("Mod"), "map_20071/keys/mod.json", {"keys": []})
        self.assertEqual(self.run_check("Mod"), [])

    def test_a_script_its_package_doesnt_list(self):
        # A mod, 2026-11-20: the script file shipped, the package without it: "didn't start (not in this map's list?)"
        write(self.folder("Mod"), f"{PKG}/package.json", package("sc_map_20071_1"))
        write(self.folder("Mod"), f"{PKG}/Map_20071_1/sc_new.json", {})
        errs = self.run_check("Mod")
        self.assertEqual(len(errs), 1)
        self.assertIn("sc_new.json: not listed", errs[0])

    def test_a_script_the_games_package_doesnt_list(self):
        write(self.folder("Mod"), f"{PKG}/Map_20071_1/sc_new.json", {})
        errs = self.run_check("Mod")
        self.assertTrue(errs and "the game's" in errs[0], errs)

    def test_a_script_replacing_the_games_is_fine(self):
        write(self.folder("Mod"), f"{PKG}/Map_20071_1/sc_map_20071_1.json", {"changed": 1})
        self.assertEqual(self.run_check("Mod"), [])

    def test_a_listed_script_that_isnt_anywhere(self):
        write(self.folder("Mod"), f"{PKG}/package.json", package("sc_map_20071_1", "sc_missing"))
        errs = self.run_check("Mod")
        self.assertTrue(errs and "lists Map_20071_1/sc_missing" in errs[0], errs)

    def test_names_listed_twice(self):
        write(self.folder("Mod"), f"{PKG}/package.json", package("sc_map_20071_1", "sc_map_20071_1"))
        errs = self.run_check("Mod")
        self.assertTrue(any("listed twice" in e for e in errs), errs)

    def test_json_that_doesnt_parse(self):
        write(self.folder("Mod"), "battleextradata/Assets/x.json", "{oops")
        errs = self.run_check("Mod")
        self.assertTrue(errs and "doesn't parse" in errs[0], errs)

    def test_table_ids_twice(self):
        write(self.folder("Mod"), "master/Assets/GameAssets/Serial/Data/Master/item.csv", "id,name\n1,a\n1,b\n")
        errs = self.run_check("Mod")
        self.assertTrue(errs and "ids twice" in errs[0], errs)

    def test_text_keys_twice(self):
        write(self.folder("Mod"), "message/Assets/GameAssets/Serial/Data/Message/system_en.txt", "K_1\tone\nK_1\tagain\n")
        errs = self.run_check("Mod")
        self.assertTrue(errs and "keys twice" in errs[0], errs)

    def test_a_row_wider_than_the_header(self):
        # a quoted comma is one cell; row 3 has one cell too many
        write(self.folder("Mod"), "master/Assets/GameAssets/Serial/Data/Master/item.csv", 'id,a,b\n1,"x,y",2\n2,x,y,2\n')
        errs = self.run_check("Mod")
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("item.csv: row 3 has 4 cells, the header 3", errs[0])

    def test_a_new_text_key_one_language_lacks(self):
        text = "message_xbox/Assets/GameAssets/Serial/Data/MessageXbox/system_{}.txt"
        for lang in ("en", "de"):
            write(self.game, text.format(lang), "K_1\tone\nK_2\ttwo\n")
        # a changed line of the game's needs no other language: the game has those
        write(self.folder("Mod"), text.format("en"), "K_1\tchanged\n")
        write(self.folder("Mod"), text.format("de"), "K_2\tchanged\n")
        self.assertEqual(self.run_check("Mod"), [])
        write(self.folder("Mod"), text.format("en"), "K_1\tchanged\nK_NEW\tnew\n")
        errs = self.run_check("Mod")
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("system_de.txt: lacks 1 keys this folder adds in en: ['K_NEW']", errs[0])
        # without the game's files a new key can't be told from a changed one: nothing is said
        self.assertEqual(M.check([self.folder("Mod")], vanilla=None).errors, [])

    def test_sprite_data_beside_a_rooms_picture(self):
        far = "map_far/Assets/GameAssets/Serial/Res/Map/Map_Far/BG_Far_1"
        for stem in (f"{PKG}/Map_20071_l", far):
            write(self.folder("Mod"), stem + ".png", "")
            write(self.folder("Mod"), stem + ".spritedata", "")
        errs = self.run_check("Mod")   # (the far background is a Sprite and keeps its file)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("Map_20071_l.spritedata: beside a room's tile picture", errs[0])

    def test_a_sheet_naming_a_sprite_that_isnt_there(self):
        walker = "Assets/GameAssets/Serial/Res/Chara/Map/MO_1/walk_0"
        write(self.folder("Mod"), f"mo_1/{walker}1.png", "")
        write(self.folder("Mod"), f"mo_1/{walker}1.spritedata", "")
        write(self.folder("Mod"), "mo_1/Assets/GameAssets/Serial/Res/Chara/Map/MO_1/MO_1.atlas", f"walk_01;{walker}1\n")
        self.assertEqual(self.run_check("Mod"), [])
        write(self.folder("Mod"), "mo_1/Assets/GameAssets/Serial/Res/Chara/Map/MO_1/MO_1.atlas",
              f"walk_01;{walker}1\nwalk_02;{walker}2\n")
        errs = self.run_check("Mod")
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("MO_1.atlas: 1 of its sprites have no .spritedata in this folder: ['walk_02']", errs[0])

    def test_two_folders_one_package(self):
        # A mod's map_20071 package hid a mod's (2026-11-20): the game reads one copy
        for name in ("A", "B"):
            write(self.folder(name), f"{PKG}/package.json", package("sc_map_20071_1"))
        errs = self.run_check("A", "B")
        self.assertEqual(len(errs), 1)
        self.assertIn("in both A and B", errs[0])

    def test_two_folders_own_files_and_keys_dont_clash(self):
        for name in ("A", "B"):
            write(self.folder(name), "map_20071/keys/k.json", {"keys": []})
            write(self.folder(name), "mod_data.json", {})
        self.assertEqual(self.run_check("A", "B"), [])

    def test_the_command_line(self):
        write(self.folder("Mod"), f"{PKG}/Map_20071_1/sc_new.json", {})
        self.assertEqual(M.main([self.folder("Mod"), "--vanilla", self.game, "--quiet"]), 1)
        os.remove(os.path.join(self.folder("Mod"), *f"{PKG}/Map_20071_1/sc_new.json".split("/")))
        self.assertEqual(M.main([self.folder("Mod"), "--vanilla", self.game, "--quiet"]), 0)


if __name__ == "__main__":
    unittest.main()
