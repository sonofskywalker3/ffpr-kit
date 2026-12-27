"""Offline tests for an FF IV mod's rooms: the levels one walks on, the ways in and out, the room files the stage writes and
the check that walks them (tools/ff4_rooms.py, ff4_ways.py, ff4_map_port.py, ff4_map_check.py).

  pr/.venv/Scripts/python -m unittest discover -s pr/tests -p "test_ff4_rooms.py" -v

  * Levels: a wall between two levels, a bridge crossed over and under, a ledge; in the remaster's two layers with their
    changes one gets exactly to the cells one gets to on the SNES
  * RoomFile: objects put, changed and taken; the layer an object belongs to; ids
  * snes_path: a way that changes levels, none where the levels bar it
  * vanilla as a mod changes no room of the game's, and every room it has none for is built (skipped without the ROM and the
    game's files)
"""
import collections
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PR = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PR, "tools"))
import ff4_map_check as FC  # noqa: E402
import ff4_map_port as MP  # noqa: E402
import ff4_rooms as FR  # noqa: E402
import ff4snes as F4  # noqa: E402
from prkit import room_walk as RW  # noqa: E402

VANILLA = F4.vanilla_rom_path()


def props(*rows):
    """A 32x32 map's first property bytes from a drawing: '.' wall, a digit the byte."""
    out = [[0] * FR.SIZE for _ in range(FR.SIZE)]
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            out[y][x] = 0 if c == "." else int(c)
    return out


def room_of(lv):
    """A remaster room of a map's levels, as MapPort.build lays its layers and layer changes."""
    grid = lambda n: {"type": "tilelayer", "name": n + "Collision", "width": 32, "height": 32,  # noqa: E731
                      "data": [0 if (x, y) in lv.open[n] else 1 for y in range(32) for x in range(32)]}
    number = {"Bottom": 0, "Ground": 1}
    objects = [{"name": n + "Object", "type": "objectgroup", "objects": [
        {"id": i, "x": x * 16, "y": y * 16, "width": 16, "height": 16, "properties": [
            {"name": "object_type", "value": RW.TO_LAYER}, {"name": "layer", "value": number[to]}]}
        for i, ((x, y), to) in enumerate(sorted(lv.switch[n].items()))]} for n in ("Bottom", "Ground")]
    return RW.Room({"layers": [grid("Bottom"), grid("Ground")]}, {"layers": objects})


class LevelsTest(unittest.TestCase):
    def same_walk(self, lv):
        room, number = room_of(lv), {"Bottom": 0, "Ground": 1}
        for at in (c for c in lv.states if not lv.p[c[1]][c[0]] & 4):       # (nobody is put on a bridge)
            mine = {(x, y) for _n, x, y in room.reach([(number[lv.grid(at)], *at)])}
            self.assertEqual(mine, FC.snes_walk(lv, at), at)

    def test_one_level_is_all_ground(self):
        lv = FR.Levels(props("111", "1.1", "111"))
        self.assertFalse(lv.two)
        self.assertEqual(lv.open["Bottom"], set())
        self.same_walk(lv)

    def test_levels_bar_a_step(self):
        # upper cells beside lower ones: no step between them but over the stairs (3)
        lv = FR.Levels(props("1112", "1..2", "1132"))
        self.assertTrue(lv.two)
        self.assertEqual(FC.snes_path(lv, [(2, 0)], (3, 0)), [(2, 0), (1, 0), (0, 0), (0, 1), (0, 2), (1, 2), (2, 2), (3, 2), (3, 1), (3, 0)])
        self.same_walk(lv)

    def test_a_bridge_keeps_the_level(self):
        # the bridge (7) is crossed from side to side on the upper level and walked under on the lower
        lv = FR.Levels(props(".2.", "171", ".2."))
        self.assertEqual(FC.snes_walk(lv, (0, 1)), {(0, 1), (1, 1), (2, 1)})
        self.assertEqual(FC.snes_walk(lv, (1, 0)), {(1, 0), (1, 1), (1, 2)})
        self.assertEqual(FC.snes_path(lv, [(0, 1)], (1, 2)), [])
        self.same_walk(lv)


class RoomFileTest(unittest.TestCase):
    def room(self, grids):
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.remove(os.path.join(folder, f)) for f in os.listdir(folder)] and os.rmdir(folder))
        lay = [{"type": "tilelayer", "name": n + "Collision", "width": 3, "height": 1, "data": d} for n, d in grids.items()]
        for part, doc in (("collision", {"layers": lay}), ("entity_default", {"id": 1, "layers": []})):
            with open(os.path.join(folder, part + ".json"), "w", encoding="utf-8") as f:
                json.dump(doc, f)
        return MP.RoomFile("Map_1_2", 7, "map_1", folder)

    def test_objects_come_change_and_go(self):
        room = self.room({"Ground": [0, 0, 1]})
        room.add(MP.POINT, (1, 0), {"object_id": 4})
        door = room.add(MP.DOOR, (0, 0), {"map_id": 3, "point_id": 1})
        self.assertEqual((door["entity_id"], room.next_id((MP.POINT,))), (2, 5))
        (layer, o, p, at), = room.objects(MP.DOOR)
        self.assertEqual((layer, at, o["gid"], p["map_id"]), ("GroundObject", (0, 0), MP.GIDS[MP.DOOR], 3))
        room.set(o, map_id=9)
        self.assertEqual([p["map_id"] for _l, _o, p, _c in room.objects(MP.DOOR)], [9])
        self.assertEqual(MP.props(o)["map_id"], 9)
        room.remove(o)
        self.assertEqual([p["object_type"] for _l, _o, p, _c in room.objects()], [MP.POINT])
        self.assertEqual(room.touched, {"entity_default"})

    def test_an_object_belongs_to_the_layer_walked_on(self):
        room = self.room({"Bottom": [0, 1, 0], "Ground": [1, 0, 0]})
        self.assertEqual([room.object_layer((x, 0)) for x in range(2)], ["BottomObject", "GroundObject"])
        self.assertEqual(room.object_layers((2, 0)), ["BottomObject", "GroundObject"])

    def test_a_changed_cell_is_like_the_nearest_of_its_level(self):
        # the remaster walks the upper level on Bottom here
        room = self.room({"Bottom": [0, 1, 1], "Ground": [1, 0, 1]})
        was, now = FR.Levels(props("12.")), FR.Levels(props("121"))
        self.assertEqual(MP.MapPort.like_near(room, now, was, {(2, 0)}, (2, 0), 0, 0), {"Bottom": True, "Ground": False})


class CheckTest(unittest.TestCase):
    def test_nobody_walks_through_a_chest_or_past_the_edge(self):
        chest = {"id": 1, "x": 16, "y": 0, "width": 16, "height": 16, "properties": [
            {"name": "object_type", "value": FC.CHEST}, {"name": "collision", "value": True}]}
        door = {"id": 2, "x": 0, "y": 16, "width": 16, "height": 16, "properties": [{"name": "object_type", "value": RW.GOTO_MAP}]}
        room = RW.Room({"layers": [{"type": "tilelayer", "name": "GroundCollision", "width": 3, "height": 2, "data": [0] * 6}]},
                       {"layers": [{"name": "GroundObject", "type": "objectgroup", "objects": [chest, door]}]})
        self.assertEqual(FC.Check.shut(room, 0, 0), {(1, 0)})
        self.assertEqual(FC.Check.shut(room, 0, 1), {(1, 0)})
        self.assertEqual(FC.Check.shut(room, 1, 0), {(1, 0), (0, 1)})       # (the door is past the west edge)
        self.assertNotIn((1, 1, 0), room.reach([(1, 0, 0)], shut={(1, 0)}))


@unittest.skipUnless(os.path.exists(VANILLA) and os.path.isdir(MP.E.GAME_DIR), "needs FF II's ROM and the game's files")
class VanillaTest(unittest.TestCase):
    def test_vanilla_as_a_mod_keeps_the_games_rooms(self):
        import port_ff4
        with open(VANILLA, "rb") as f:
            van = f.read()
        with tempfile.TemporaryDirectory() as out:
            p = port_ff4.Port(van, "VanillaTest", van, out=out, combat="snes")
            mp = MP.MapPort(p)
            plan = mp.plan()
        kept = {m for m, rows in MP.E.alignment().items() if any(MP.E.room_size(r[1])[0] for r in rows)}
        self.assertEqual(collections.Counter(how for m, (how, _r, _c) in plan.items() if m in kept), {"same": len(set(plan) & kept)})
        self.assertEqual({how for m, (how, _r, _c) in plan.items() if m not in kept}, {"build"})


if __name__ == "__main__":
    unittest.main()
