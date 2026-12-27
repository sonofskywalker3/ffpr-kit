"""tools/one_sheet.py: a room of several tile sheets on the one the game draws it from."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import one_sheet as O

HEIGHT = 32


def sheet(drawn):
    """32x32 squares of 16 pixels, bottom row first, with something in the squares of `drawn` (from the top left)"""
    w = 32 * O.SIDE
    rgba = bytearray(4 * w * HEIGHT * O.SIDE)
    for t in drawn:
        rgba[4 * ((HEIGHT * O.SIDE - 1 - t // 32 * O.SIDE) * w + t % 32 * O.SIDE) + 3] = 255
    return w, HEIGHT * O.SIDE, bytes(rgba)


def tileset(name, first, moving=None):
    ts = {"name": name, "image": name + ".png", "firstgid": first, "tilecount": 1024, "columns": 32}
    if moving:
        ts["tiles"] = [{"id": t, "animation": [{"duration": 100, "tileid": f} for f in fs]} for t, fs in moving.items()]
    return ts


def room(*sets, **layers):
    return {"width": 2, "height": 2, "tilesets": list(sets), "layers": [
        {"name": "TileGroup", "type": "group", "layers": [{"name": n, "type": "tilelayer", "data": d} for n, d in layers.items()]}]}


FLIP = 0x80000000


class OneSheet(unittest.TestCase):
    def test_the_sheet_with_most_tiles_stays(self):
        tm = room(tileset("a", 1), tileset("b", 1025), BottomLayer=[1025 + 7, 1025 + 8, 1025 + 9, 1 + 4],
                  UpperLayer=[0, 0, 0, (1 + 4) | FLIP])
        out, new, own, borrowed = O.one(tm, {"a": sheet({4}), "b": sheet({1, 2, 7, 8, 9})})
        self.assertEqual((own, [t["name"] for t in out["tilesets"]], out["tilesets"][0]["firstgid"]), ("b", ["b"], 1))
        self.assertEqual(borrowed, {"a": [3, 4]})           # the first square b leaves empty (0 stays: no tile)
        bottom, upper = (lay["data"] for lay in out["layers"][0]["layers"])
        self.assertEqual((bottom, upper), ([8, 9, 10, 4], [0, 0, 0, 4 | FLIP]))
        self.assertEqual(tm["tilesets"][0]["name"], "a")    # the room given is left alone

    def test_a_borrowed_tile_brings_its_animation(self):
        tm = room(tileset("a", 1), tileset("b", 1025, {5: [5, 6]}), BottomLayer=[1, 2, 3, 1025 + 5])
        out, _, own, borrowed = O.one(tm, {"a": sheet({0, 1, 2}), "b": sheet({5, 6})})
        self.assertEqual((own, borrowed), ("a", {"b": [3, 5, 4, 6]}))
        self.assertEqual(out["tilesets"][0]["tiles"], [{"id": 3, "animation": [{"duration": 100, "tileid": 3},
                                                                              {"duration": 100, "tileid": 4}]}])

    def test_squares_of_its_own_animations_and_marks_stay_free(self):
        self.assertEqual(O.empty(sheet(set(range(1, 960)) - {40, 41}), tileset("a", 1, {40: [40, 41]})), [])

    def test_a_full_sheet_says_so(self):
        tm = room(tileset("a", 1), tileset("b", 1025), BottomLayer=[1, 2, 3, 1025])
        with self.assertRaisesRegex(ValueError, "a has no room"):
            O.one(tm, {"a": sheet(range(1024)), "b": sheet({0})})

    def test_a_built_mod(self):
        with tempfile.TemporaryDirectory() as mod:
            at = mod + "/map_30791/Assets/GameAssets/Serial/Res/Map/Map_30791/"
            for name, tm in (("Map_30791_8", room(tileset("a", 1), BottomLayer=[1, 0, 0, 0])),
                             ("Map_30791_9", room(tileset("a", 1), tileset("b", 1025), BottomLayer=[1, 2, 3, 1025 + 5]))):
                os.makedirs(at + name)
                with open(at + name + "/tilemap.json", "w", encoding="utf-8") as f:
                    json.dump(tm, f)
            call = '{"Mnemonics": [{"sValues": ["KIT:tiles 1,1=#%d/0/0/3 1,2=4,4:1"]}]}'
            with open(at + "Map_30791_9/sc_x.json", "w", encoding="utf-8") as f:
                f.write(call % (1025 + 9))
            with open(mod + "/colors.json", "w", encoding="utf-8") as f:
                json.dump({"grades": {"176": "AAA"}, "rooms": {"731": {"map": "Map_30791_9", "grade": "176"}}}, f)
            asked = []

            def sheets(group, name):
                asked.append((group, name))
                return sheet({0, 1, 2} if name == "a" else {5, 9})
            done = O.lower(mod, mod + "/colors.json", {"Map_30791_9": 731}, sheets, log=lambda *a: None)
            self.assertEqual((done, asked), ({"Map_30791_9": 2}, [("map_30791", "a"), ("map_30791", "b")]))
            with open(mod + "/colors.json", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["rooms"]["731"],
                                 {"map": "Map_30791_9", "grade": "176", "sheet": "a", "tiles": {"b": [3, 5, 4, 9]}})
            with open(at + "Map_30791_9/sc_x.json", encoding="utf-8") as f:
                self.assertEqual(f.read(), call % 5)            # the scene's own tile too, and a copied cell as it was
            self.assertEqual((O.mixed(mod), O.lower(mod, mod + "/colors.json", {})), ([], {}))


if __name__ == "__main__":
    unittest.main()
