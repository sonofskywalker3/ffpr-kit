"""A mod's rooms drawn from more than one tile sheet, made into what the Pixel Remaster can show.

A tilemap may name any number of tilesets, but the game draws a whole room from one (MapTileGroupData.TileTexture, its
first): a tile of another shows whatever its own sheet has at that place. None of the games' rooms names two. A mod's may:
a converted room takes the best tile of any sheet its map group has.

`lower` turns every such room of a built mod into one sheet, the one it takes most tiles from. The tiles of the others go
to squares that sheet leaves empty, on the player's machine (PrKit/RoomColors.cs copies them while the room is up, so no
picture ships): the room's tilemap and the tile changes in its scripts (`KIT:tiles x,y=#...`) get the squares' numbers,
and the mod's room colors file says which tile goes where.

  python tools/one_sheet.py MOD_FOLDER         list the rooms of a built mod that name more than one sheet
"""
import copy
import glob
import json
import os
import re
import sys

import snes_rooms as R

ROOMS = "/map_*/Assets/GameAssets/Serial/Res/Map/*/*/tilemap.json"
SIDE = 16
KEPT = 960          # the last two rows hold the editor's own marks (objects name them)
CALL = re.compile(r"=#(\d+)/(\d+)/(\d+)/(\d+)")


def _layers(layers):
    for layer in layers or []:
        if layer.get("data"):
            yield layer
        yield from _layers(layer.get("layers"))


def _read(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def mixed(folder):
    """The tilemap.json of every room of a built mod that names more than one sheet."""
    return [p.replace("\\", "/") for p in sorted(glob.glob(folder + ROOMS)) if len(_read(p)["tilesets"]) > 1]


def frames(tileset):
    """{tile: its animation's frames} of a tileset"""
    return {t["id"]: t["animation"] for t in tileset.get("tiles") or [] if t.get("animation")}


def empty(sheet, tileset):
    """The squares of a sheet (w, h, rgba, as pr_images reads it: the last row of pixels is the first of tile 0) nothing is
    drawn in and no animation uses."""
    w, h, rgba = sheet
    across, moving = w // SIDE, frames(tileset)
    used = {0, *moving, *(f["tileid"] for a in moving.values() for f in a)}

    def blank(tile):
        x, y = tile % across * SIDE, h - (tile // across + 1) * SIDE
        return not any(any(rgba[4 * ((y + row) * w + x) + 3:4 * ((y + row) * w + x + SIDE):4]) for row in range(SIDE))
    return [t for t in range(min(KEPT, tileset["tilecount"])) if t not in used and blank(t)]


def one(tilemap, sheets, calls=()):
    """A tilemap on one sheet: (the new tilemap, {old number: new} for every tile it or `calls` (lists of numbers) name,
    the sheet's name, {other sheet: [square, tile, ...]}). `sheets`: {name: (w, h, rgba)}. Numbers without flips."""
    sets = sorted(tilemap["tilesets"], key=lambda ts: ts["firstgid"], reverse=True)

    def tile(gid):
        ts = next(ts for ts in sets if gid >= ts["firstgid"])
        return R.atlas_of(ts), gid - ts["firstgid"]
    named = {g & ~R.FLIPS for layer in _layers(tilemap["layers"]) for g in layer["data"] if g}
    named |= {g & ~R.FLIPS for call in calls for g in call if g}
    tiles = {g: tile(g) for g in sorted(named)}
    by_name = {R.atlas_of(ts): ts for ts in reversed(sets)}
    count = {n: sum(s == n for s, _ in tiles.values()) for n in by_name}
    own = max(by_name, key=lambda n: count[n])
    moving = {n: frames(ts) for n, ts in by_name.items()}
    entry = copy.deepcopy(by_name[own])
    entry["firstgid"] = 1
    free, at, taken = iter(empty(sheets[own], entry)), {}, {t for s, t in tiles.values() if s == own}

    def square(sheet, t):
        if sheet == own:
            return t
        if (sheet, t) not in at:
            try:
                at[sheet, t] = next(s for s in free if s not in taken)
            except StopIteration:
                raise ValueError(f"{own} has no room for the tiles of {sorted(set(by_name) - {own})}") from None
            if t in moving[sheet]:
                entry.setdefault("tiles", []).append({"id": at[sheet, t], "animation": [
                    dict(f, tileid=square(sheet, f["tileid"])) for f in moving[sheet][t]]})
        return at[sheet, t]
    new = {g: 1 + square(*of) for g, of in tiles.items()}
    out = copy.deepcopy(tilemap)
    out["tilesets"] = [entry]
    for layer in _layers(out["layers"]):
        layer["data"] = [new[g & ~R.FLIPS] | (g & R.FLIPS) if g else 0 for g in layer["data"]]
    borrowed = {}
    for (sheet, t), s in at.items():
        borrowed.setdefault(sheet, []).extend((s, t))
    return out, new, own, borrowed


def _call(new):
    def number(g):
        return new[g & ~R.FLIPS] | (g & R.FLIPS) if g else 0
    return lambda m: "=#" + "/".join(str(number(int(g))) for g in m.groups())


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def lower(folder, colors, ids, sheet=None, log=print):
    """Every room of a built mod on one sheet, in place. `colors`: the mod's room colors file (RoomColors.cs), which gets
    their borrowed tiles; ids: {PR map: map id}; sheet(map group, name): a sheet's (w, h, rgba), the game's unless given."""
    sheet = sheet or R.group_atlas
    doc = _read(colors) if os.path.exists(colors) else {"grades": {}, "rooms": {}}
    done = {}
    for path in mixed(folder):
        room = os.path.basename(os.path.dirname(path))
        tm = _read(path)
        scripts = {p: open(p, encoding="utf-8-sig").read() for p in glob.glob(os.path.dirname(path) + "/sc_*.json")}
        scripts = {p: text for p, text in scripts.items() if CALL.search(text)}
        calls = [[int(g) for g in c] for text in scripts.values() for c in CALL.findall(text)]
        group = os.path.relpath(path, folder).replace("\\", "/").split("/")[0]
        sheets = {n: sheet(group, n) for n in map(R.atlas_of, tm["tilesets"])}
        out, new, own, borrowed = one(tm, sheets, calls)
        _write(path, json.dumps(out, ensure_ascii=False, separators=(",", ":")))
        for p, text in scripts.items():
            _write(p, CALL.sub(_call(new), text))
        if borrowed:
            doc["rooms"].setdefault(str(ids[room]), {"map": room}).update(sheet=own, tiles=borrowed)
        done[room] = sum(map(len, borrowed.values())) // 2
    if done:
        doc["rooms"] = dict(sorted(doc["rooms"].items(), key=lambda kv: int(kv[0])))
        _write(colors, json.dumps(doc, indent=1))
        log(f"one sheet a room: {len(done)} rooms took tiles of others ({sum(done.values())} squares)")
    return done


def main(argv):
    if len(argv) != 1:
        raise SystemExit(__doc__)
    for path in mixed(argv[0]):
        print(os.path.basename(os.path.dirname(path)), [R.atlas_of(ts) for ts in _read(path)["tilesets"]])


if __name__ == "__main__":
    main(sys.argv[1:])
