"""Check Magicite folders before a test run installs or loads them: game-free, a few seconds (tools/test_batch.py's
pre-flight runs it, so a broken folder bounces back before a launch; the modding kit ships it).

    .venv/Scripts/python tools/magicite_check.py FOLDER [FOLDER...] [--vanilla DIR] [--max N] [--quiet]

Each folder (a Magicite mod folder: <group>/Assets/GameAssets/Serial/..., keys/, files of the mod's own):
  * every .json parses;
  * a master table (.csv) has a header and unique ids (its first column), and every row has as many cells as the
    header (the game reads cells by position); a text file (key<TAB>text lines) has each key once;
  * a text key of the folder's own (one the game's file doesn't have) is in every language the folder ships that
    file in: a language without it shows no text. Checked only with the game's files (DIR);
  * a room's tile picture (Res/Map/Map_<id>/.../*.png) has no .spritedata beside it: Magicite then loads the
    picture as a Sprite where the map needs a texture, and the map draws black or never finishes loading (Magicite's
    own export writes those files: delete them). The far and near backgrounds (Map_Far, Map_Near) keep theirs;
  * every sprite a sheet (.atlas, "name;path" lines) names has its .spritedata in this folder: Magicite reads it
    from there and nowhere else;
  * a map package (Res/Map/Map_<id>/package.json): its maps' names are unique, and so are the names in each of a
    map's lists (script, entity, route_instruction); every asset a map names (tilemap, collision, entity_default,
    each script and entity) is a file of this folder or of the game (DIR, default pr/vanilla, the same path);
  * every script or entity file (sc_*.json / ev_*.json) beside a map package is listed by that package (this
    folder's, else the game's): one that isn't never runs ("script ... didn't start (not in this map's list?)",
    a mod, 2026-11-20).
Two or more folders: an asset path that two of them ship (the game reads one copy and the other folder's changes
vanish: tools/magicite_merge.py makes one folder of them); keys/*.json and files outside <group>/Assets aside.
Exit 1 with the errors (the first N, default 20, then a count) when there are any; else 0 and a summary line.
"""
import argparse
import csv
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SCRIPTISH = re.compile(r"^(sc|ev)_.+\.json$")
LIST_KEYS = ("script", "entity", "route_instruction")
ASSET_KEYS = ("tilemap", "collision", "entity_default")
TEXT_DIRS = ("/Message/", "/MessageXbox/")   # the Steam copy's text, the Microsoft Store copy's
ROOM_FILE = re.compile(r"/Res/Map/Map_\d+/")   # a numbered room's files (Map_Far and Map_Near aren't)
TEXT_FILE = re.compile(r"^(.+)_([A-Za-z]+)\.txt$")   # system_en.txt: the file, the language


def default_vanilla():
    try:
        import prdata as P
        return P.VANILLA
    except Exception:   # (a kit without the game's data: listed assets are then checked in the folder only)
        return None


def walk(folder):
    """relative paths ("/"-separated) of every file under folder"""
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
        for n in files:
            out.append(os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/"))
    return sorted(out)


def is_asset(rel):
    """a game asset (<group>/Assets/...), not keys/ or a mod's own file"""
    parts = rel.split("/")
    return len(parts) > 2 and parts[1] == "Assets"


class Checker:
    def __init__(self, vanilla=None):
        self.vanilla = vanilla
        self.errors = []
        self.files = 0
        self.game_packages = {}   # the game's map packages read so far: {rel: listed assets or None}

    def err(self, folder, rel, what):
        self.errors.append(f"{os.path.basename(os.path.normpath(folder))}/{rel}: {what}")

    def load_json(self, folder, rel):
        try:
            with open(os.path.join(folder, rel), encoding="utf-8-sig") as f:
                return json.load(f)
        except (OSError, ValueError) as e:
            self.err(folder, rel, f"doesn't parse ({str(e)[:160]})")
            return None

    def game_has(self, rel):
        return bool(self.vanilla) and os.path.isfile(os.path.join(self.vanilla, *rel.split("/")))

    def check_folder(self, folder):
        files = walk(folder)
        self.files += len(files)
        have = set(files)
        lower = {f.lower() for f in files}
        packages = {}
        texts = {}   # {(directory, file): {language: (rel, keys)}}: one text file in each language the folder ships
        for rel in files:
            low = rel.lower()
            if low.endswith(".json"):
                data = self.load_json(folder, rel)
                if data is not None and rel.endswith("/package.json") and "/Res/Map/" in rel:
                    packages[rel] = data
            elif low.endswith(".csv") and is_asset(rel):
                self.check_csv(folder, rel)
            elif low.endswith(".txt") and any(d in rel for d in TEXT_DIRS):
                keys = self.check_text(folder, rel)
                m = TEXT_FILE.match(rel.rsplit("/", 1)[-1])
                if keys is not None and m:
                    texts.setdefault((rel.rsplit("/", 1)[0], m.group(1)), {})[m.group(2)] = (rel, set(keys))
            elif low.endswith(".spritedata") and ROOM_FILE.search(rel) and low[:-len(".spritedata")] + ".png" in lower:
                self.err(folder, rel, "beside a room's tile picture: Magicite loads the picture as a Sprite, and the map "
                                      "draws black or never loads (delete this file, keep the .png)")
            elif low.endswith(".atlas") and is_asset(rel):
                self.check_sheet(folder, rel, lower)
        for _, langs in sorted(texts.items()):
            self.check_languages(folder, langs)
        for rel, data in packages.items():
            self.check_package(folder, rel, data, have)
        # scripts and entities beside a package must be listed by it (this folder's package, else the game's)
        for rel in files:
            name = rel.rsplit("/", 1)[-1]
            if not SCRIPTISH.match(name) or "/Res/Map/" not in rel:
                continue
            parts = rel.split("/")
            if len(parts) < 3:
                continue
            pkg_dir = "/".join(parts[:-2])          # .../Map_20071
            asset = "/".join(parts[-2:])[:-len(".json")]   # Map_20071_1/sc_x
            pkg_rel = pkg_dir + "/package.json"
            listed = self.listed_assets(folder, pkg_rel, packages)
            if listed is None:
                self.err(folder, rel, f"no map package lists it (no {pkg_rel} here or in the game)")
            elif asset not in listed:
                self.err(folder, rel, f"not listed in {pkg_rel} ({'this folder' if pkg_rel in packages else 'the game'}'s): "
                                      f"the map never runs it")

    def listed_assets(self, folder, pkg_rel, packages):
        data = packages.get(pkg_rel)
        if data is None:
            if pkg_rel not in self.game_packages:
                game = None
                if self.game_has(pkg_rel):
                    try:
                        with open(os.path.join(self.vanilla, *pkg_rel.split("/")), encoding="utf-8-sig") as f:
                            game = self.listed_of(json.load(f))
                    except (OSError, ValueError):
                        game = None
                self.game_packages[pkg_rel] = game
            return self.game_packages[pkg_rel]
        return self.listed_of(data)

    @staticmethod
    def listed_of(data):
        out = set()
        for m in data.get("map") or []:
            for k in LIST_KEYS:
                for item in m.get(k) or []:
                    if isinstance(item, dict) and item.get("asset"):
                        out.add(item["asset"])
        return out

    def check_package(self, folder, rel, data, have):
        if not isinstance(data, dict) or not isinstance(data.get("map", []), list):
            self.err(folder, rel, "a map package without a map list")
            return
        pkg_dir = rel[:-len("/package.json")]
        names = [m.get("name") for m in data.get("map") or [] if isinstance(m, dict)]
        dup = sorted({n for n in names if names.count(n) > 1})
        if dup:
            self.err(folder, rel, f"maps named twice: {dup[:5]}")
        for m in data.get("map") or []:
            if not isinstance(m, dict):
                self.err(folder, rel, "a map entry that isn't an object")
                continue
            assets = [m[k] for k in ASSET_KEYS if isinstance(m.get(k), str) and m.get(k)]
            for k in LIST_KEYS:
                items = m.get(k) or []
                inames = [it.get("name") for it in items if isinstance(it, dict)]
                dup = sorted({n for n in inames if inames.count(n) > 1})
                if dup:
                    self.err(folder, rel, f"{m.get('name')}: {k} names listed twice: {dup[:5]}")
                assets += [it["asset"] for it in items if isinstance(it, dict) and it.get("asset")]
            for a in assets:
                f = f"{pkg_dir}/{a}.json"
                if f not in have and not self.game_has(f):
                    self.err(folder, rel, f"{m.get('name')}: lists {a}, which is neither in this folder nor the game's")

    def check_csv(self, folder, rel):
        try:
            with open(os.path.join(folder, rel), encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(io.StringIO(f.read())))
        except (OSError, UnicodeDecodeError, csv.Error) as e:
            self.err(folder, rel, f"doesn't read as CSV ({e})")
            return
        if not rows or not rows[0]:
            self.err(folder, rel, "no header")
            return
        if rows[0][0].strip().lower() != "id":
            return   # (a table keyed otherwise: not checked)
        seen, dup = set(), []
        for r in rows[1:]:
            if not r or not r[0].strip():
                continue
            if r[0] in seen:
                dup.append(r[0])
            seen.add(r[0])
        if dup:
            self.err(folder, rel, f"ids twice: {sorted(set(dup))[:8]}")
        wide = [(n, len(r)) for n, r in enumerate(rows[1:], 2) if r and len(r) != len(rows[0])]
        if wide:
            self.err(folder, rel, f"row {wide[0][0]} has {wide[0][1]} cells, the header {len(rows[0])}"
                                  + (f" ({len(wide) - 1} more rows like it)" if len(wide) > 1 else ""))

    def check_sheet(self, folder, rel, lower):
        """a sprite sheet: "name;path" lines, the path from the group's folder and without an extension"""
        try:
            with open(os.path.join(folder, rel), encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        except (OSError, UnicodeDecodeError) as e:
            self.err(folder, rel, f"doesn't read ({e})")
            return
        group = rel.split("/", 1)[0]
        missing = []
        for line in lines:
            cells = line.split(";")
            if len(cells) < 2 or not cells[0].strip():
                continue   # (Magicite skips a line without a name)
            path = f"{group}/{cells[1].strip()}.spritedata".replace("\\", "/")
            if path.lower() not in lower:
                missing.append(cells[0].strip())
        if missing:
            self.err(folder, rel, f"{len(missing)} of its sprites have no .spritedata in this folder: {missing[:5]}")

    def check_languages(self, folder, langs):
        """a key of the folder's own that one of its languages has and another hasn't; langs {language: (rel, keys)}"""
        if len(langs) < 2:
            return
        every = set().union(*(keys for _, keys in langs.values()))
        for lang, (rel, keys) in sorted(langs.items()):
            game = self.game_keys(rel) if every - keys else None
            if game is None:
                continue   # (without the game's file a new key can't be told from one the game has in every language)
            lacking = every - keys - game
            if lacking:
                others = sorted(o for o, (_, k) in langs.items() if o != lang and lacking & k)
                self.err(folder, rel, f"lacks {len(lacking)} keys this folder adds in {', '.join(others)}: "
                                      f"{sorted(lacking)[:5]}")

    def game_keys(self, rel):
        """the keys of the game's own copy of a text file, or None when its files aren't here or have no such file"""
        if not self.game_has(rel):
            return None
        try:
            with open(os.path.join(self.vanilla, *rel.split("/")), encoding="utf-8-sig") as f:
                return {l.split("\t", 1)[0] for l in f.read().splitlines() if "\t" in l}
        except (OSError, UnicodeDecodeError):
            return None

    def check_text(self, folder, rel):
        """-> the file's keys, or None when it isn't key<TAB>text lines"""
        try:
            with open(os.path.join(folder, rel), encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        except (OSError, UnicodeDecodeError) as e:
            self.err(folder, rel, f"doesn't read ({e})")
            return None
        keys = [l.split("\t", 1)[0] for l in lines if "\t" in l]
        if len(keys) < len([l for l in lines if l.strip()]) // 2:
            return None   # (not key<TAB>text lines)
        seen, dup = set(), []
        for k in keys:
            if k in seen:
                dup.append(k)
            seen.add(k)
        if dup:
            self.err(folder, rel, f"keys twice: {sorted(set(dup))[:8]}")
        return keys

    def check_across(self, folders):
        owner = {}
        for folder in folders:
            for rel in walk(folder):
                if not is_asset(rel):
                    continue
                if rel in owner:
                    self.errors.append(f"{rel}: in both {os.path.basename(os.path.normpath(owner[rel]))} and "
                                       f"{os.path.basename(os.path.normpath(folder))} (the game reads one: merge them, "
                                       f"tools/magicite_merge.py)")
                else:
                    owner[rel] = folder


def check(folders, vanilla="default"):
    """-> Checker (its .errors) for these folders"""
    c = Checker(default_vanilla() if vanilla == "default" else vanilla)
    for f in folders:
        if not os.path.isdir(f):
            c.errors.append(f"{f}: no such folder")
            continue
        c.check_folder(f)
    if len(folders) > 1:
        c.check_across([f for f in folders if os.path.isdir(f)])
    return c


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--vanilla", default="default", help="the game's files (default pr/vanilla); 'none': this folder only")
    ap.add_argument("--max", type=int, default=20)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    c = check(a.folders, None if a.vanilla == "none" else a.vanilla)
    if c.errors:
        for e in c.errors[:a.max]:
            print("  " + e)
        if len(c.errors) > a.max:
            print(f"  ... {len(c.errors) - a.max} more")
        print(f"magicite check: {len(c.errors)} errors in {len(a.folders)} folder(s), {c.files} files")
        return 1
    if not a.quiet:
        print(f"magicite check: ok ({len(a.folders)} folder(s), {c.files} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
