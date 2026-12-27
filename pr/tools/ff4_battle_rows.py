"""Rows a FINAL FANTASY IV SNES mod's battle rules need in the Pixel Remaster's tables: new commands and their abilities, the
spells its weapons cast, random draws, command sets, and rows that change with an event switch.

port_ff4's stage port_battle makes one BattleRows and hands it to the mod's own rows(b) (ff4_battle.py: "rows" of the rules):

    b.ability(1, "Bane", ability_wait=2)              a copy of an ability row (with its name) -> its id
    b.spell(0x40, use_value=0)                        a copy of the row of an SNES attack, for something that isn't a spell list
    b.command(1, "Bane", ability_id=bane)             a copy of a command row
    b.function_group((38, 36), (41, 215))             the group of functions, found or made
    b.draw(1, [(ability, weight), ..])                what a random ability draws from (group None: a new one)
    b.command_sets({0x14: bane, ..})                  every character's commands from the ROM's table
    b.start_spells()                                  what every character knows on joining
    b.casts("21/BE40", range(1, 0x70), ..)            what weapons cast: {content: {"chance", "ability"}}
    b.switch("..", (0xD7, {"command": {27: {..}}}))   rows that differ once an event switch is set (PrKit/SwitchRows)

Whatever the PR has no row for is told through port.skip and left out.
"""
import switch_rows
from snes_port import with_icon

NO_ABILITY_LIST = {"ability_group_id": 0, "use_job_group_id": 4, "condition_group_id": 0, "use_value": 0}
FUNCTIONS, VALUES = 3, 3
# the attacks that always land one hit, on bosses too: all monsters have for themselves but one stretch (03/D141, the US game's)
SURE = (range(0x5F, 0x94), range(0xA0, 0xA1), range(0xA9, 0xC0))
# SNES battle command -> the PR's command row (the names are the US game's; 05, 07.. are its leftovers of the Japanese one)
COMMANDS = {0x00: 1, 0x01: 3, 0x02: 7, 0x03: 8, 0x04: 9, 0x05: 10, 0x06: 11, 0x07: 28, 0x08: 22, 0x09: 24, 0x0A: 23, 0x0C: 13, 0x0D: 25,
            0x0E: 26, 0x0F: 27, 0x10: 18, 0x11: 20, 0x12: 19, 0x13: 14, 0x14: 31, 0x16: 16, 0x17: 17, 0x18: 15, 0x19: 34}
# a command another one takes the place of for a while, right behind it in the PR's list: Hide - Return, Cover - Cease Cover
FOLLOWS = {24: 58, 14: 57}
COMMAND_SLOTS = 6
TWO_WEAPONS = 210                    # the ability that lets its owner hold a weapon in each hand


class BattleRows:
    def __init__(self, port, sure=SURE):
        self.sure = sure
        self.port, self.mm = port, port.mm
        self.switches = []           # combat.json's "switch_rows"
        self.by_job = {}             # combat.json's "command_lists"
        self.follows = dict(FOLLOWS)
        self.commands = dict(COMMANDS)
        self.copies = {}             # {ability made here: the SNES attack it is}

    def of(self, rows):
        """What the mod's rows(b) gives back, with the PR's ids as text keys: json has no other."""
        def keyed(v):
            return {str(k): keyed(x) for k, x in v.items()} if isinstance(v, dict) else [keyed(x) for x in v] if isinstance(v, (list, tuple)) else v
        return keyed(rows(self) or {})

    # --- rows -------------------------------------------------------------------------------------
    def table(self, name):
        return self.mm.table(name)

    def key(self, what, text):
        key = f"{self.port.name.upper()}_BATTLE_{what}"
        self.mm.text("system_en")[key] = text
        return key

    def _named(self, ability, text=None, like=None):
        """The content row a battle takes an ability's name from: its own text, or another ability's name."""
        content = self.table("content")
        values = {"mes_id_name": "None", "mes_id_battle": "None", "mes_id_description": "None", "icon_id": 0, "type_id": 4, "type_value": ability}
        if text is not None:
            values["mes_id_name"] = self.key(f"ABILITY_{ability}", text)
        elif like is not None:
            row = next((r for r in content.rows.values() if r["type_id"] == "4" and r["type_value"] == str(like)), None)
            if row:
                values.update(mes_id_name=row["mes_id_name"], icon_id=row["icon_id"])
        return content.add(values)

    def ability(self, copy_of, name=None, **columns):
        """A new ability row; name None: the copied one's."""
        t = self.table("ability")
        new = t.add(columns, copy_of=copy_of)
        t.set(new, "sort_id", new)
        self._named(new, name, copy_of)
        return new

    def spell(self, slot, picture=None, name=None, **columns):
        """A copy of an SNES attack's row that no spell list holds; picture: the attack it looks like. None without a row."""
        row = self.port.spell_row(slot)
        if row is None:
            self.port.skip(f"battle rows: attack {slot:02X} has no PR ability")
            return None
        values = {**NO_ABILITY_LIST, **({"invalid_boss": 0} if any(slot in r for r in self.sure) else {}), **columns}
        if picture:
            seen = self.port.spell_row(picture)
            if seen is None:
                self.port.skip(f"battle rows: attack {picture:02X}, the look of a {slot:02X}, has no PR ability")
            else:
                values["battle_effect_asset_id"] = self.table("ability").rows[seen]["battle_effect_asset_id"]
        new = self.ability(row, name, **values)
        self.copies[new] = slot
        return new

    def rows_of(self, slot):
        """Every PR ability that is this SNES attack: its own row and the copies in spell lists, weapons and commands."""
        from ff4_battle import attack_rows
        return sorted(row for row, s in attack_rows(self.port, self.copies).items() if s == slot)

    def contents(self, *items):
        """The content ids of these SNES items, those the PR has a row for."""
        found = {i: self.port.content_of_item(i) for i in items}
        for i in (i for i, c in found.items() if not c):
            self.port.skip(f"battle rows: item {i:02X} has no PR row")
        return [c for c in found.values() if c]

    def command(self, copy_of, name=None, **columns):
        t = self.table("command")
        new = t.add(columns, copy_of=copy_of)
        if name:
            key = self.key(f"COMMAND_{new}", name)
            t.set(new, "mes_id_name", key)
            t.set(new, "mes_id_name2", key)
        return new

    def set(self, table, row, **columns):
        for col, value in columns.items():
            self.table(table).set(row, col, value)

    def name(self, command, text):
        """Another name for a command the PR has: every text it is told by."""
        row = self.table("command").rows[command]
        for key in {row["mes_id_name"], row["mes_id_name2"]} - {"None", ""}:
            self.mm.text("system_en")[key] = text

    def function_group(self, *functions):
        """The group of up to three (function, value1, value2, value3), found or made."""
        if len(functions) > FUNCTIONS:
            raise ValueError(f"a group holds {FUNCTIONS} functions, not {len(functions)}")
        want = {}
        for k in range(FUNCTIONS):
            f = (tuple(functions[k]) if k < len(functions) else ()) + (0,) * (1 + VALUES)
            want[f"function{k + 1}_id"] = str(f[0])
            want.update({f"function{k + 1}_value{v}": str(f[v]) for v in range(1, VALUES + 1)})
        t = self.table("function_group")
        for i, r in t.rows.items():
            if all((r[c] or "0") == v for c, v in want.items()):
                return i
        return t.add(want)

    def conditions(self, group):
        return {int(r["condition_id"]) for r in self.table("condition_group").rows.values() if r["group_id"] == str(group)}

    def condition_group(self, conditions):
        """The group that holds exactly these conditions, each always, found or made."""
        want, t, groups = set(conditions), self.table("condition_group"), {}
        for r in t.rows.values():
            groups.setdefault(int(r["group_id"]), []).append(r)
        for g, rows in groups.items():
            if {int(r["condition_id"]) for r in rows} == want and all(r["type_id"] == "1" and (r["invocation_rate"] or "0") == "0" for r in rows):
                return g
        new = max(groups) + 1
        for c in sorted(want):
            t.add({"group_id": new, "condition_id": c, "type_id": 1, "invocation_rate": 0})
        return new

    def also_off(self, commands, *conditions):
        """The commands can't be used in these conditions either."""
        t = self.table("command")
        for c in commands:
            t.set(c, "condition_group_id", self.condition_group(self.conditions(int(t.rows[c]["condition_group_id"] or 0)) | set(conditions)))

    def draw(self, group, rows):
        """What function 46 with this group picks from, by weight: (ability, weight[, only in one of this condition group])."""
        t = self.table("ability_random_group")
        old = [i for i, r in t.rows.items() if group is not None and r["group_id"] == str(group)]
        if group is None:
            group = max(int(r["group_id"]) for r in t.rows.values()) + 1
        rows = [(*r, 0)[:3] for r in rows]
        for k, (ability, weight, condition) in enumerate(rows):
            values = {"group_id": group, "ability_id": ability, "invocation_rate": weight, "condition_group_id": condition}
            if k < len(old):
                self.set("ability_random_group", old[k], **values)
            else:
                t.add(values)
        # a mod can't take a row away: what is left over goes to a group nothing draws from
        for i in old[len(rows):]:
            t.set(i, "group_id", 9999)
        return group

    # --- characters -------------------------------------------------------------------------------
    def command_rows(self, record, status):
        """The PR's commands of a set of the ROM (5 SNES commands, FF ends it) for the character of that status row."""
        out = []
        for code in record:
            if code == 0xFF:
                break
            pr = self.commands.get(code)
            pr = pr.get(status) if isinstance(pr, dict) else pr
            if pr is None:
                self.port.skip(f"battle rows: command {code:02X} of character {status} has no PR row")
                continue
            out += [pr] + ([self.follows[pr]] if pr in self.follows else [])
        if len(out) > COMMAND_SLOTS:
            raise ValueError(f"character {status}: {len(out)} commands, the PR's list holds {COMMAND_SLOTS}")
        return out

    def command_record(self, member):
        at = self.port.mod.rip.span("characterBattleCommands")[0] + 5 * member
        return self.port.mod.data[at:at + 5]

    def slots(self, commands):
        return {f"command_id{k + 1}": (commands[k] if k < len(commands) else 0) for k in range(COMMAND_SLOTS)}

    def command_sets(self, codes=None):
        """Every character's commands by the set of the party member they join as. -> {status row: [command..]}"""
        self.commands.update(codes or {})
        out = {}
        for slot, c in enumerate(self.port.mod.characters()):
            status = self.port.idm.character(slot)
            if status is None:
                continue
            out[status] = self.command_rows(self.command_record(c["props"]["initEquip"]), status)
            self.set("character_status", status, **self.slots(out[status]))
        allowed = self.table("command")
        for command in {x for l in out.values() for x in l}:
            allowed.set(command, "job_group_id", 4)            # who has it is the set's business: all jobs
        return out

    def in_job(self, status, job, commands):
        """The character has these commands in that job, whatever the row says (PrKit/CommandLists)."""
        self.by_job.setdefault(str(status), {})[str(job)] = commands

    def start_spells(self, own=None):
        """What each character knows on joining: the start of their class's lists in the ROM. own: {status row: {attack: ability}}
        for a list whose abilities are other rows. Who fights with both hands gets the PR's trait for it. -> {status row: group}"""
        lists, classes, out = self.port.mod.spell_lists(), self.port.mod.class_spell_lists(), {}
        t = self.table("character_status")
        for slot, c in enumerate(self.port.mod.characters()):
            status = self.port.idm.character(slot)
            if status is None:
                continue
            known = [s for l in classes.get(c["props"]["class"], ()) if l is not None for s in lists[l]["initial"]]
            rows = []
            for s in known:
                row = (own or {}).get(status, {}).get(s) or self.port.spell_row(s)
                if row is None:
                    self.port.skip(f"battle rows: character {status} joins with attack {s:02X}, which has no PR ability")
                elif row not in rows:
                    rows.append(row)
            if c["props"]["rightHanded"] and c["props"]["leftHanded"]:
                rows.append(TWO_WEAPONS)
            group = int(t.rows[status]["ability_random_group_id"] or 0)
            used = sum(int(r["ability_random_group_id"] or 0) == group for r in t.rows.values()) > 1
            now = {int(r["ability_id"]) for r in self.table("ability_random_group").rows.values() if r["group_id"] == str(group)}
            if now == set(rows):
                continue
            out[status] = 0 if not rows else self.draw(None if used or not group else group, [(r, 0) for r in rows])
            t.set(status, "ability_random_group_id", out[status])
        return out

    def hands(self):
        """Which hand holds the weapon, by the character's record: right 1, left 2, both 3."""
        for slot, c in enumerate(self.port.mod.characters()):
            status = self.port.idm.character(slot)
            if status is not None:
                self.set("character_status", status, dominant_arm=c["props"]["rightHanded"] + 2 * c["props"]["leftHanded"])

    # --- commands' times --------------------------------------------------------------------------
    def wait(self, code, table="13/FE89"):
        """How long an SNES command takes, as the PR counts it (ability_wait): 0 at once, n: a turn / n. A command of more than
        a turn (the byte's top bit) is one of a turn."""
        n = self.bytes(f"{table[:3]}{int(table[3:], 16) + code:04X}", 1)[0]
        return 1 if n & 0x80 else n

    def waits(self, codes):
        """The times of these commands in their abilities: {SNES command: ability}."""
        for code, ability in codes.items():
            self.set("ability", ability, ability_wait=self.wait(code))

    def bytes(self, where, n):
        from ff4_battle import rom_bytes
        return rom_bytes(self.port.mod.data, where, n)

    # --- monsters ---------------------------------------------------------------------------------
    def thefts(self, slots=3):
        """What Steal can take from each monster: the first things of its drop list."""
        t = self.table("monster")
        for m in self.port.mod.monsters():
            row = self.port.monster_row(m.id)
            if row not in t.rows:
                continue
            for k in range(slots):
                self.set("monster", row, **{f"steal_content_id{k + 1}": self.port.content_of_item(m.drops[k]) or 0})

    # --- weapons ----------------------------------------------------------------------------------
    def drains(self, functions=((13, 5, 100, 1),), bit=0x40):
        """The weapons whose element record says they drain (the wearer gets what the blow took), and no others."""
        t, group = self.table("weapon"), self.function_group(*functions)
        drain = {str(i) for i, r in self.table("function_group").rows.items() if r["function1_id"] == str(functions[0][0])}
        for item in self.port.mod.items():
            table, row = self.port.idm.item(item.id) or ("", 0)
            if item.kind != "weapon" or table != "weapon":
                continue
            if item.element_status.get("element", 0) & bit:
                t.set(row, "wear_function_group_id", group)
            elif t.rows[row]["wear_function_group_id"] in drain:
                t.set(row, "wear_function_group_id", 0)

    def flagged(self, table, size, bit, items=range(256)):
        """The contents of the items whose first byte in a table of `size` bytes an item has this bit."""
        bank, addr = (int(x, 16) for x in table.split("/"))
        found = [i for i in items if self.bytes(f"{bank + (addr + size * i - 0x8000) // 0x8000:02X}/"
                                                f"{0x8000 + (addr + size * i - 0x8000) % 0x8000:04X}", 1)[0] & bit]
        return sorted({c for c in map(self.port.content_of_item, found) if c})

    def casts(self, table, items, own=None):
        """A mod's table of what its weapons cast: 4 bytes an item (chance of 100, attack, power, the attack it looks like).
        own: {item: ability} for those with a row of their own. -> {content: {"chance", "ability"}}"""
        bank, addr = (int(x, 16) for x in table.split("/"))
        made, out = {}, {}
        for item in items:
            chance, slot, power, picture = self.bytes(f"{bank:02X}/{addr + 4 * item:04X}", 4)
            content = self.port.content_of_item(item)
            if not chance or not content:
                continue
            if item in (own or {}):
                out[content] = {"chance": chance, "ability": own[item]}
                continue
            if (slot, power, picture) not in made:
                made[slot, power, picture] = self.spell(slot, None if picture == slot else picture, accuracy_rate=100, standard_value=power)
            if made[slot, power, picture] is not None:
                out[content] = {"chance": chance, "ability": made[slot, power, picture]}
        return out

    # --- switches ---------------------------------------------------------------------------------
    def attack_names(self, about, *switches, names=None):
        """The names attacks have while an event switch is set, as the ROM's own routine gives them: (switch, {address: value} of
        the RAM that says so). names: {name in the ROM: name written in full}."""
        plain, content = self.port.mod.attack_names(), self.table("content")
        shown = {**self.mm.data.messages("system"), **self.mm.text("system_en")}
        keys, choices = {}, []
        for r in content.rows.values():
            if r["type_id"] == "4" and r["mes_id_name"] not in ("", "None"):
                keys.setdefault(int(r["type_value"]), r["mes_id_name"])
        for switch, ram in switches:
            texts = {}
            for slot, name in enumerate(self.port.mod.attack_names(ram)):
                if name and name != plain[slot]:
                    key = keys.get(self.port.spell_row(slot))
                    if key is None:
                        self.port.skip(f"battle rows: attack {slot:02X} ({name} while {switch:02X} is set) has no PR name")
                    else:
                        texts[key] = with_icon(shown.get(key, ""), (names or {}).get(name, name))
            choices.append((switch, {}, texts))
        self.switch(about, *choices)

    def switch(self, about, *choices):
        """Rows and texts that differ by event switches: (switch, {table: {row: {column: value}}}[, {key: text}]), the first
        that is set counts. Call it when the rows are final: the plain side is what they are now."""
        self.switches.append(switch_rows.entry(self.mm, about, *choices))
