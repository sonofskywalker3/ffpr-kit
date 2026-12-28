"""An FF V port's rows read as the SNES records they stand for, so that a ROM can fight with them.

What a column means is learned from the plain game, whose records and rows are both known: a routine's name and its attack
type, an element's id and its bit, the ability of a weapon's spell. Nothing here comes from the porter's own tables: a
mistake there would be made here as well and both would agree.

A row is read as what the port changed: a field whose column reads as the plain remaster's stays the plain game's, so what
the remaster itself has otherwise (Rows.remaster lists it) is on no one's account. A field with no words for what the port
wrote is named in the record's `unknown`.
"""
import os
import re
from collections import Counter, namedtuple
from types import SimpleNamespace

import ff5_idmap as M5
import ff5snes as F5
import snes_pr_map as SM
from prkit import weapon_procs as WP

from .ff5 import ALWAYS, NOTHING_WORN, Attack, Game, Unit

SAFE = "1"                                   # condition_group.type_id of a status a monster is safe from
Read = namedtuple("Read", "record procs unknown")     # procs: the record for a run where the weapon's spell comes (below)


MONSTER = {"speed": "agility", "attack": "attack", "attack_mult": "attack_count", "evade": "evasion_rate", "defense": "defense",
           "magic": "magic", "mdefense": "ability_defense", "mevade": "magic_evasion_rate", "hp": "hp", "mp": "mp", "level": "lv"}
ELEMENTS = ("element_weak", "element_immune", "element_absorb")
IMMUNITIES = ("status_immune1", "status_immune2", "status_immune3")
UNREAD = ("cant_evade", "cmd_immunity", "status1", "status2", "status4")      # of a monster: the PR's rows have no column for them
KEEPS_OFF = {"param2": "resistance_attribute", "param3": "resistance_condition"}      # the elements and statuses armor keeps off
ARMOR = {"evade": "evasion_rate", "defense": "defense", "mevade": "ability_evasion_rate", "mdefense": "ability_defense"}


class Rows:
    def __init__(self, port, plain):
        """port: an audit.model.Port; plain: the plain game's ROM (F5.Game)."""
        self.port, self.plain, self.idm = port, plain, M5.load()
        rel = (WP.GROUP, *WP.ASSET.split("/")[:-1], WP.ASSET.split("/")[-1] + ".json")
        self.extra, self.own_extra = port.json_file(*rel), WP.load(port.van)
        self.items, self.monsters, self.spells = plain.items(), plain.monsters(), plain.spells()
        self.bonuses = self._bonuses()
        self._learn()
        self.added = self._added()

    # --- what the plain game says each column means ------------------------------------------------------------------
    def _bonuses(self):
        """{(strength, agility, vitality, magic): the byte} of what a piece of gear can give (the table ApplyGear reads)."""
        at = GEAR_BONUSES
        table = [(b - 256 if b > 127 else b) for b in self.plain.data[at:at + 16]]
        out = {}
        for b in range(0x80, 0x100):
            low, high = table[2 * (b & 7):2 * (b & 7) + 2]
            out.setdefault(tuple(high if b & bit else low for bit in (0x40, 0x20, 0x10, 0x08)), b)
        return out

    def _group(self, table, game=False):
        rows = self.port.table(table, game=game)
        return SimpleNamespace(columns=list(next(iter(rows.values()))), rows=rows)

    def _learn(self):
        van = {t: self.port.vanilla_table(t) for t in ("weapon", "armor", "monster", "ability", "content")}
        pairs = [(it, van["weapon"][self.idm.item(it.id)[1]]) for it in self.items if it.kind == "weapon" and self.idm.item(it.id)]
        progs = {e["weapon_id"]: e["weapon_prog"] for e in self.own_extra["weapon_prog_list"]}
        routine = {e["weapon_id"]: self._routine(e) for e in self.own_extra["weapon_prog_list"]}
        by = {}
        for it, r in pairs:
            by.setdefault(progs.get(int(r["id"])), Counter())[it.props["atk_type"]] += 1
        self.types = {p: c.most_common(1)[0][0] for p, c in by.items()}

        mon = [(m, van["monster"][self.idm.monster(m.id)]) for m in self.monsters if self.idm.monster(m.id) in van["monster"]]
        learned = lambda table, fields, col: SM.GroupTable(self._group(table, True)).learn(  # noqa: E731
            [(_mask(m.props, fields), int(r[col])) for m, r in mon]).bits
        bits = learned("attribute_group", ELEMENTS, "resistance_attribute")
        self.immune_bits = learned("condition_group", IMMUNITIES, "resistance_condition")
        self.start_bits = learned("condition_group", ("status3",), "initial_condition")
        self.kind_bits = learned("species_group", ("creature_type",), "species")
        # an element's id says its bit, the member's type what it does there (weak to it, safe, absorbs): elements that only ever
        # come together leave nothing else to tell them apart by
        alone = {b: next(iter(m)) for b, m in bits.items() if len(m) == 1}
        self.element_of = {m[0]: b for b, m in alone.items() if b < 8}
        by = {}
        for it, r in pairs:
            w = F5.weapon_fields(it.props)
            if w.get("element") and not w["element"] & w["element"] - 1 and r["attribute_id"] != "0":
                by.setdefault(r["attribute_id"], Counter())[w["element"].bit_length() - 1] += 1
        self.element_of.update({a: c.most_common(1)[0][0] for a, c in by.items()})
        does = {Counter(m[1] for b, m in alone.items() if b // 8 == i).most_common(1)[0][0]: i for i in range(len(ELEMENTS))}
        self.element_bits = {8 * i + b: {(a, what)} for what, i in does.items() for a, b in self.element_of.items()}

        # the ability a weapon casts, the command it gives way to, the status it adds, what using it does -> the record's
        self.cast, self.gives_way, self.adds, self.casts_by, self.used, self.routines = {}, {}, {}, {}, {}, {}
        listed = {k: {e[key]: e for e in self.own_extra[k]} for k, key in
                  (("add_ability_weapon", "weapon_id"), ("change_ability_by_weapon", "content_id"), ("add_condition_weapon", "content_id"))}
        for it, r in pairs:
            p, w, content = it.props, int(r["id"]), self.idm.item_content(it.id)
            if w in listed["add_ability_weapon"]:
                self.cast[listed["add_ability_weapon"][w]["ability_id"]] = p["param3"]
            if content in listed["change_ability_by_weapon"] and p["properties"] & F5.COMMANDS:
                self.gives_way[listed["change_ability_by_weapon"][content]["change_ability_id"]] = p["param3"]
            if content in listed["add_condition_weapon"]:
                status = listed["add_condition_weapon"][content]["add_condition_id"]
                if "spell" in F5.WEAPON_PARAMETERS[p["atk_type"]]:
                    self.casts_by[status] = p["param3"]         # (the remaster has the spell's status on the hit)
                elif "status" in F5.WEAPON_PARAMETERS[p["atk_type"]]:
                    self.adds[status] = (p["param2"], p["param3"])
            elif p["properties"] & F5.CASTS and w not in listed["add_ability_weapon"]:
                self.routines[routine.get(w)] = p["param3"]     # (a routine that is the spell: the harps')
            if r["trigger_ability_id"] != "0":
                self.used[int(r["trigger_ability_id"])] = p["item_magic"]
        # a spell's own row, or a copy of it, which has its name
        self.spell_rows = {self.idm.spell(s.id): s.id for s in self.spells if self.idm.spell(s.id) is not None}
        self.named = {}
        for r in van["content"].values():
            if int(r["type_value"]) in self.spell_rows and self.idm.content(("ability", int(r["type_value"]))) == int(r["id"]):
                self.named.setdefault(r["mes_id_name"], []).append(self.spell_rows[int(r["type_value"])])
        # a status with a spell's name is what the ROM's code does with that spell: for the bits no monster has alone
        lasting = {}
        for status, r in self.port.vanilla_table("condition").items():
            if r["mes_id_name"] in self.named:
                lasting.setdefault(self.named[r["mes_id_name"]][0], set()).add((str(status), SAFE, "0"))
        for bit, spell in self._statuses(lasting).items():
            if len(self.immune_bits.get(bit, ())) != 1:
                self.immune_bits[bit] = lasting[spell]
        # (a bit that only ever comes with others got theirs too: it says nothing alone)
        for bits in (self.immune_bits, self.start_bits):
            for b in [b for b, m in bits.items() if any(k != b and x and x <= m for k, x in bits.items())]:
                del bits[b]
        # what a bit says nowhere in the plain remaster, though the plain game's monsters have it, no row of a port's says
        self.wordless = {}
        for fields, col, table, bits in self.masks():
            says = [(_mask(m.props, fields), self.bits(table, r[col], bits, True)) for m, r in mon]
            self.wordless[col] = sum(1 << b for b in range(8 * len(fields)) if any(a >> b & 1 for a, _ in says) and not any(a & s & 1 << b for a, s in says))
        # the attack types of the spells' programs
        by = {}
        for s in self.spells:
            r = van["ability"].get(self.idm.spell(s.id))
            if r:
                by.setdefault(r["process_prog"], Counter())[s.props["atk_type"] & 0x7F] += 1
        self.programs = {p: c.most_common(1)[0][0] for p, c in by.items() if p != "None"}
        # what armor keeps off: the group of the PR's that a piece has for the plain game's byte
        worn = [(it, van["armor"][self.idm.item(it.id)[1]]) for it in self.items if it.kind == "armor" and self.idm.item(it.id)]
        self.keeps_off = {k: {} for k in KEEPS_OFF}
        for k, col in KEEPS_OFF.items():
            for g in {r[col] for _, r in worn}:
                self.keeps_off[k][g] = Counter(it.props[k] for it, r in worn if r[col] == g).most_common(1)[0][0]
        # the group of the weapons a Magic Sword works on: the one with just those of the plain game
        takes = {str(self.idm.item(it.id)[1]) for it, r in pairs if F5.weapon_fields(it.props)["magic sword"]}
        self.magic_swords = next((g for g, m in self._members(True).items() if m == takes), None)
        rules = self._setting("weapon_rules")
        self.plain_items, self.escapes = set(rules.get("plain", ())), rules.get("escapes", {})

    def learn_kinds(self, monsters):
        """The creature types a port has given a species of its own: the one whose monsters are the mod's of that type."""
        rows, new = self.port.table("monster"), {}
        known = {next(iter(m))[0] for m in self.kind_bits.values()}
        for r in self.port.table("species_group").values():
            if r["species_id"] not in known:
                new.setdefault(r["species_id"], set()).add(r["group_id"])
        for species, groups in new.items():
            has = {p for p, r in rows.items() if r["species"] in groups}
            for bit in range(8):
                of = {self.idm.monster(m.id) for m in monsters if m.props["creature_type"] >> bit & 1} & rows.keys()
                if bit not in self.kind_bits and of and of <= has:
                    self.kind_bits[bit] = {(species,)}

    def _members(self, game):
        out = {}
        for r in self.port.table("weapon_group", game=game).values():
            out.setdefault(r["group_id"], set()).add(r["weapon_id"])
        return out

    def _setting(self, name):
        """One of the battle rules the port asks the kit's plugin for (its combat.json)."""
        return (self.port.json_file("combat.json") or {}).get(name, {})

    def masks(self):
        """[(a monster's fields that are bits, the row's column of them, its groups' table, {bit: members})]"""
        return ((ELEMENTS, "resistance_attribute", "attribute_group", self.element_bits),
                (IMMUNITIES, "resistance_condition", "condition_group", self.immune_bits),
                (("status3",), "initial_condition", "condition_group", self.start_bits),
                (("creature_type",), "species", "species_group", self.kind_bits))

    def _statuses(self, spells):
        """{bit of the three immunity bytes: the spell that sets it alone}, by casting them on the plain game's code."""
        game, spells = Game(bytes(self.plain.data), plain=bytes(self.plain.data)), sorted(spells)
        out = {}
        for s, o in zip(spells, game.attacks([Attack(Unit(worn=NOTHING_WORN), Unit(worn=NOTHING_WORN), spell=s, percent=ALWAYS) for s in spells])):
            now = {8 * i + b for run in o.runs for (who, k), (x, y) in run.changes.items() if who == "on" for i, f in enumerate(("status1", "status2", "status3"))
                   if k == f for b in range(8) if y & ~x & 1 << b}
            if len(now) == 1:
                out.setdefault(now.pop(), s)
        return out

    @staticmethod
    def _routine(e):
        return tuple(e.get(k) for k in ("weapon_prog", "data_a", "data_b", "data_c"))

    def spell_of(self, ability):
        """The SNES spell an ability row stands for: one the plain game's weapons cast, the spell's own, or a copy named so
        (two spells can share a name: the one whose row is most like it)."""
        if ability in self.cast:
            return self.cast[ability]
        if ability in self.spell_rows:
            return self.spell_rows[ability]
        if not hasattr(self, "_names"):
            self._names = {int(r["type_value"]): r["mes_id_name"] for r in self.port.table("content").values() if r["type_id"] == ABILITIES}
        rows, own = self.port.table("ability"), {s: p for p, s in self.spell_rows.items()}
        unlike = lambda s: sum(v != rows[ability][k] for k, v in rows[own[s]].items())       # noqa: E731
        return min(self.named.get(self._names.get(ability), ()), key=unlike, default=None)

    def bits(self, table, group, learned, game=False):
        """The SNES bits of a group of the PR's: each bit one of whose members is in it (as much of a member as `learned` says)."""
        key = (table, game)
        cache = self.__dict__.setdefault("_groups", {})
        if key not in cache:
            cache[key] = SM.GroupTable(self._group(table, game)).groups
        have = cache[key].get(int(group), set())
        return sum(1 << b for b, m in learned.items() if any(x == h[:len(x)] for x in m for h in have))

    # --- gear the plain remaster has no row for ----------------------------------------------------------------------
    def _added(self):
        """{SNES item: (kind, row, content)} of the gear the port gave a row of its own, whose name's key says which it is."""
        out = {}
        for r in self.port.table("content").values():
            of = re.fullmatch(r"MSG_ITEM_NAME_PRKIT_([0-9A-F]{2})", r["mes_id_name"])
            if of and r["type_id"] in GEAR:
                out[int(of[1], 16)] = GEAR[r["type_id"]], int(r["type_value"]), int(r["id"])
        return out

    def gear_row(self, snes_id, kind):
        """(row, content, whether the port added it) of a piece of gear, None when the port has none."""
        if snes_id in self.added:
            of, row, content = self.added[snes_id]
            return (row, content, True) if of == kind else None
        found = self.idm.item(snes_id)
        return (found[1], self.idm.item_content(snes_id), False) if found and found[0] == kind else None

    # --- weapons ----------------------------------------------------------------------------------------------------
    def _pr_weapon(self, wid, content, game):
        """A weapon's row and its entries in the battle data as the same fields (None: no words for it)."""
        r = self.port.table("weapon", game=game).get(wid)
        extra = self.own_extra if game else self.extra
        if r is None:
            return None
        entry = lambda k, key, of: next((e for e in extra[k] if e[key] == of), None)       # noqa: E731
        prog, cast = entry("weapon_prog_list", "weapon_id", wid) or {}, entry("add_ability_weapon", "weapon_id", wid)
        way, status = entry("change_ability_by_weapon", "content_id", content), entry("add_condition_weapon", "content_id", content)
        raises = entry("attribute_enhancement_weapon", "content_id", content)
        stats = tuple(int(r[s]) for s in F5.GEAR_STATS)
        used = int(r["trigger_ability_id"])
        cast = (cast["ability_per"], self.spell_of(cast["ability_id"])) if cast else (0, 0)
        if status and status["add_condition_id"] in self.casts_by and status["add_condition_id"] not in self.adds:
            cast, status = (status["add_condition_per"], self.casts_by[status["add_condition_id"]]), None
        if self._routine(prog) in self.routines:       # (its routine does this whatever else is added to it)
            cast = (100 if not cast[1] else cast[0], self.routines[self._routine(prog)])
        out = {"power": int(r["attack"]), "type": self.types.get(prog.get("weapon_prog")), "strength": prog.get("data_b", 0),
               "hit": (int(r["accuracy_rate"]), prog.get("data_a", 0)), "crit": int(r["critical_rate"]), "cost": prog.get("data_c", 0),
               "kind": self.bits("species_group", r["effective_species"], self.kind_bits, game),
               "element": sum({1 << self.element_of[a] for a in self._elements(r, game) if a in self.element_of}),
               "stats": self.bonuses.get(stats) if any(stats) else 0x80,
               "raises": sum(1 << self.element_of[str(a)] for a in (raises or {}).get("attribute_ids", ()) if str(a) in self.element_of),
               "spell": cast[1], "chance": cast[0],
               "status": (status["add_condition_id"], status["add_condition_per"]) if status else None,
               "command": (way["ability_per"], self.command_of(way["change_ability_id"])) if way else None,
               "use": F5.NO_USE if not used else self.used.get(used, self.spell_of(used)),
               "magic sword": str(wid) in self._members(game).get(self.magic_swords, ())}
        if used and used not in self.used and out["use"] is not None and entry("use_destory_item_by_weapon", "content_id", content):
            out["use"] |= F5.BREAKS
        return out

    def command_of(self, ability):
        """The command an ability is: as the plain game's weapons have it, else its own number (the PR's first abilities are the
        commands, in their order)."""
        return self.gives_way.get(ability, ability if ability < 0x60 else None)

    def _elements(self, r, game):
        cache = self.__dict__.setdefault("_attributes", {})
        if game not in cache:
            cache[game] = {}
            for g in self.port.table("attribute_group", game=game).values():
                cache[game].setdefault(g["group_id"], set()).add(g["attribute_id"])
        return cache[game].get(r["attribute_group_id"], set()) if r["attribute_group_id"] != "0" else {r["attribute_id"]} - {"0"}

    def weapon(self, snes_id, mod):
        """The port's weapon as a SNES record, or None when the PR has no row for it. mod: the mod's own record (props)."""
        found, van = self.gear_row(snes_id, "weapon"), self.items[snes_id].props
        if not found:
            return None
        row, content, added = found
        now = self._pr_weapon(row, content, False)
        was = dict.fromkeys(now or ()) if added else self._pr_weapon(row, content, True)
        if now is None or was is None:
            return None
        old, theirs = F5.weapon_fields(van), F5.weapon_fields(mod)
        # left alone by the port and by the mod: the plain game's
        f = {k: old[k] if k in old and now[k] == was[k] and (theirs.get(k) == old[k] or now[k] is None) else now[k] for k in now}
        unknown = [k for k in ("type", "stats", "spell", "use") if now[k] is None and (added or was[k] is not None)]
        if f["stats"] and theirs["stats"] and F5.gear_stats(f["stats"]) == F5.gear_stats(theirs["stats"]):
            f["stats"] = theirs["stats"]       # (two bytes that give the same)
        if content in self.plain_items:
            f["command"] = now["command"]
        if isinstance(f["hit"], tuple):       # the row's rate and its routine's: the one that is further from the mod's
            f["hit"] = max(f["hit"], key=lambda h: abs(h - (theirs.get("hit") or h)))
        if f["status"] is not None and isinstance(f["status"], tuple):
            f["status chance"], f["status"] = self.adds.get(f["status"][0], (0, 0))
        else:
            f["status chance"] = old.get("status chance", 0)
        rec = dict(van)
        rec["power"], rec["atk_type"] = f["power"], van["atk_type"] if f["type"] is None else f["type"]
        rec["element_stats"] = f["raises"] or (0x80 if f["stats"] is None else f["stats"])
        rec["item_magic"] = F5.NO_USE if f["use"] is None else f["use"]
        # what the remaster does for the item stays the plain game's, unless the port has the kit take it away
        special = 0 if content in self.plain_items else van["properties"] & ~F5.WEAPON_SPECIALS["magic sword"]
        rec["properties"] = special & ~(F5.CASTS | F5.COMMANDS) | F5.WEAPON_SPECIALS["magic sword"] * bool(f["magic sword"])
        if theirs["type"] != van["atk_type"] and old["command"] and not was["command"] and content not in self.plain_items:
            unknown.append("command")          # (Double Lance's second blow, the remaster's own)
        casts = bool(f["chance"]) and f["spell"] is not None
        if casts or not theirs.get("chance") and mod["properties"] & F5.CASTS:      # (a spell that never comes)
            rec["properties"] |= F5.CASTS
        if f["command"]:
            rec["properties"] |= F5.COMMANDS
        same_type = rec["atk_type"] == van["atk_type"]
        for name, k in zip(F5.WEAPON_PARAMETERS.get(rec["atk_type"], (None,) * 3), ("param1", "param2", "param3")):
            if name is None:
                rec[k] = van[k] if same_type else 0
            elif name in ("chance", "spell"):
                pair = f["command"] or ((f["chance"], f["spell"]) if casts else (0, 0))
                rec[k] = pair[name == "spell"] or 0
            else:
                rec[k] = f.get(name) or 0
        out, procs = self._gear(rec), None
        if rec["atk_type"] == F5.RODS and casts:
            procs = self._gear(dict(rec, param3=f["spell"]))
        return Read(out, procs or out, unknown)

    @staticmethod
    def _gear(p):
        return bytes(p[k] & 0xFF for k in F5.ATTACK_INFO)

    # --- monsters, spells, armor ------------------------------------------------------------------------------------
    def monster(self, snes_id, mod):
        """The port's monster as a SNES record. mod: the mod's props."""
        pid, tables = self.idm.monster(snes_id), [self.port.table("monster", game=g) for g in (False, True)]
        if pid is None or any(pid not in t for t in tables):
            return None
        van, rec, unknown = self.monsters[snes_id].props, dict(self.monsters[snes_id].props), []
        now, was = (t[pid] for t in tables)
        for k, col in MONSTER.items():
            if now[col] != was[col] or mod[k] != van[k] and int(was[col]) != van[k]:
                rec[k] = int(now[col])
        for fields, col, table, learned in self.masks():
            a, b, old, dumb = self.bits(table, now[col], learned), self.bits(table, was[col], learned, True), _mask(van, fields), self.wordless[col]
            new = (old & ~(b & ~a) | a & ~b) & ~dumb | _mask(mod, fields) & dumb
            for i, k in enumerate(fields):
                rec[k] = new >> 8 * i & 0xFF
        unknown = [k for k in UNREAD if mod[k] != van[k]]
        return Read(self.pack_monster(rec), None, unknown)

    @staticmethod
    def pack_monster(p):
        return b"".join(p[k].to_bytes(2 if k in F5.WORD_FIELDS else 1, "little") for k in F5.MONSTER_STATS)

    def spell(self, snes_id, mod):
        """The port's row of a spell or a monster's attack as a SNES record."""
        pid, tables = self.idm.spell(snes_id), [self.port.table("ability", game=g) for g in (False, True)]
        if pid is None or any(pid not in t for t in tables):
            return None
        now, was = (t[pid] for t in tables)
        rec, unknown = dict(self.spells[snes_id].props), []
        for k, col in (("mp_cost", "use_value"), ("param1", "data_a"), ("param2", "data_b"), ("param3", "data_c")):
            if now[col] != was[col]:
                rec[k] = int(now[col])
        if now["process_prog"] != was["process_prog"]:
            rec["atk_type"] = self.programs.get(now["process_prog"], rec["atk_type"])
            unknown += ["atk_type"] * (now["process_prog"] not in self.programs)
        unknown += [c for c in ("attribute_group_id", "attribute_id", "condition_group_id", "accuracy_rate", "attack_count", "adding_hit_rate",
                                "valid_hit_rate", "standard_value", "battle_function_group_id") if now[c] != was[c]]
        rec["mp"] = rec["mp"] & 0x80 | rec["mp_cost"]
        return Read(bytes(rec[k] for k in F5.MAGIC_INFO), None, unknown)

    def armor(self, snes_id, mod):
        found, van = self.gear_row(snes_id, "armor"), self.items[snes_id].props
        tables = [self.port.table("armor", game=g) for g in (False, True)]
        if not found or any(found[0] not in t for t in tables[:1 if found[2] else 2]):
            return None
        now = tables[0][found[0]]
        was = dict.fromkeys(now, "") if found[2] else tables[1][found[0]]
        rec, unknown = dict(van), []
        raw = {"evade": "item_magic", "defense": "power", "mevade": "atk_type", "mdefense": "param1"}      # one layout with the weapons'
        for k, col in ARMOR.items():
            if now[col] != was[col] or mod[k] != van[k] and int(was[col]) != van[k]:
                rec[raw[k]] = int(now[col])
        old, new = (tuple(int(r[s] or 0) for s in F5.GEAR_STATS) for r in (was, now))
        if old != new:
            rec["element_stats"] = self.bonuses.get(new, 0x80) if any(new) else 0x80
            unknown += ["stats"] * (new not in self.bonuses)
        for k, col in KEEPS_OFF.items():
            if now[col] != was[col] or mod[k] != van[k]:
                rec[k] = self.keeps_off[k].get(now[col], van[k])
                unknown += [k] * (now[col] not in self.keeps_off[k])
        unknown += ["properties"] * (mod["properties"] != van["properties"])
        return Read(self._gear(rec), None, unknown)

    # --- the remaster's own ------------------------------------------------------------------------------------------
    def remaster(self):
        """[(kind, SNES id, name, field, the plain game's, the plain remaster's)]: where its data isn't the plain game's."""
        out = []
        for it in self.items:
            found = self.idm.item(it.id)
            if it.kind == "weapon" and found and found[0] == "weapon":
                pr, snes = self._pr_weapon(found[1], self.idm.item_content(it.id), True), F5.weapon_fields(it.props)
                pr["hit"] = pr["hit"][0]
                if snes.get("status"):
                    snes["status"] = (snes.get("status chance"), snes["status"])
                    pr["status"] = self.adds.get(pr["status"][0]) if pr["status"] else None
                if snes.get("command") and pr["command"] and pr["command"][1] is None:
                    pr["command"] = None
                snes["stats"], pr["stats"] = snes["stats"] or 0x80, pr["stats"] or None
                if not snes.get("chance"):
                    snes["spell"] = 0
                out += [("weapon", it.id, it.name, k, snes[k], pr[k]) for k in snes if k in pr and snes[k] != pr[k]]
            elif it.kind == "armor" and found and found[0] == "armor":
                r = self.port.vanilla_table("armor")[found[1]]
                out += [("armor", it.id, it.name, k, it.props[k], int(r[c])) for k, c in ARMOR.items() if int(r[c]) != it.props[k]]
        rows = self.port.vanilla_table("monster")
        for m in self.monsters:
            r = rows.get(self.idm.monster(m.id))
            if r:
                out += [("monster", m.id, m.name, k, m.props[k], int(r[c])) for k, c in MONSTER.items() if int(r[c]) != m.props[k]]
                for fields, col, table, learned in self.masks():
                    a, b = _mask(m.props, fields), self.bits(table, r[col], learned, True)
                    if (a ^ b) & sum(1 << k for k in learned) & ~self.wordless[col]:
                        out.append(("monster", m.id, m.name, "/".join(fields), hex(a), hex(b)))
        rows = self.port.vanilla_table("ability")
        for s in self.spells:
            r = rows.get(self.idm.spell(s.id))
            if r:
                out += [("spell", s.id, s.name, k, s.props[k], int(r[c])) for k, c in (("mp_cost", "use_value"), ("param1", "data_a"), ("param2", "data_b"),
                        ("param3", "data_c")) if int(r[c]) != s.props[k] and int(r[c])]
        return out


def _mask(props, fields):
    """Bytes of a record as one number."""
    return sum(props[f] << 8 * i for i, f in enumerate(fields))


GEAR_BONUSES = 0x112880                      # what a piece of gear's stat byte adds, 8 pairs (D1/2880)
ABILITIES = "4"                              # content.csv's type of an ability
GEAR = {"2": "weapon", "3": "armor"}         # and those of gear
if not os.path.exists(M5.PATH):
    raise FileNotFoundError(M5.PATH)
