"""The battle rules of a FINAL FANTASY IV SNES mod for the kit's FF IV battle hosts (PrKit/Ff4/Snes*.cs): the "ff4_battle"
block of the port's combat.json, in the PR's ids.

What stands in a table of the ROM is read here. What a mod wrote into its code is told by the mod: a dictionary of rules in
SNES ids, each with the bytes that prove it at its address, so another version of the ROM is noticed (port_ff4.Port(battle=...)):

    {"proof": {"21/908D": "a2 97 3a", ...},     bank/address (US 1.1) -> the bytes the rules were read from
     "hit_limit": 14999,
     "fight": {"critical_bonus": "strength", "critical_two_weapons": True, "critical_doublers": [item..],
               "fixed_items": {item: damage}, "pierce": [{"weapon": [item..], "type": creature bit, "shift": n}],
               "sure": {ability: {...}}},
     "sweeps": {ability: {"strong_from": n, "strong_jobs": [PR job..], "defense": bool, "undead_quarter": bool,
                          "spares": [creature bit..]}},
     "swings": [n..],                           a hand shows one more swing from each of these attack multipliers
     "steal": {"base", "margin", "hurt", "slots": {"held": gear, "odds": [[of 256, slot]..]},
               "mug": {"held": gear, "chance": of 256, "after": [ability..]}},
     "rewards": {"drops": {"rates": {rate in the monster's record: of 99}, "weights": [..], "twice": {"held": gear}},
                 "gil": {"held": gear}, "experience": {"held": gear}},
     "evasion": True,                           monsters evade blows and spells as their records say (the PR's never do)
     "mixed": {battle: {"monsters": [SNES monster..], "carries": n, "strong": (of, from, index)}},
                                                a battle whose monsters take the script and the counters of any of these, carry one of
                                                the first n rows of the item table, and `of` times in `from` have one of their three
                                                triples from the attack/defence table's row `index`
     "late": {battle: ticks},                   the monsters begin, the party's first turns come so many timer ticks later
     "opening": [{"attack": slot, "who": PR character, "job": PR job, "chance": of 256, "when": switch, "off": [PR condition type..]}],
     "tally": {"word", "won", "ran", "least", "most", "attack": {item: 1 or -1}},      weapons as strong as the count of fights won
     "pass_turn": {"command", "ability"},       X in the command window: the turn goes by with this ability, one that does nothing
     "any_gear": {"worn": [item..], "who": [{"character", "when"}], "users": {item: [PR character..]}},      who may equip and use
                                                anything, and an item the PR gives to some alone, for these too
     "rows": function(BattleRows) -> {..}}      the mod's own rows (ff4_battle_rows.py); what it gives back is laid over the
                                                settings, in the PR's ids

Items are SNES item ids, battles the ROM's numbers, creature bits the SNES's (0x80 = the undead); abilities are the PR's (the commands' own rows). gear:
[item..], or {PR equip slot: [item..]} for a piece that counts in that place alone.
"""
from collections import Counter

from ff4_battle_rows import SURE, BattleRows

def rom_bytes(data, where, n):
    """n bytes at "bank/address" of a LoROM image."""
    bank, addr = (int(x, 16) for x in where.split("/"))
    at = (bank & 0x7F) * 0x8000 + (addr & 0x7FFF)
    return bytes(data[at:at + n])


def proven(data, proof):
    """The addresses whose bytes aren't the ones the rules were read from."""
    wrong = []
    for where, text in proof.items():
        want = bytes.fromhex(text)
        if rom_bytes(data, where, len(want)) != want:
            wrong.append(where)
    return wrong


def species_of_bits(port):
    """{SNES creature bit: PR species id}, learned from vanilla's monsters with one bit and one species."""
    groups = {}
    for row in port.gd.table("species_group").rows.values():
        groups.setdefault(int(row["group_id"]), set()).add(int(row["species_id"]))
    votes = {}
    pr = port.gd.table("monster").rows
    for m in port.van.monsters():
        bits = m.props["creatureType"]
        pid = port.idm.monster(m.id)
        if not bits or bits & (bits - 1) or pid not in pr:
            continue
        kinds = groups.get(int(pr[pid]["species"]), set())
        if len(kinds) == 1:
            votes.setdefault(bits, Counter())[next(iter(kinds))] += 1
    return {bit: c.most_common(1)[0][0] for bit, c in votes.items()}


def critical_rates(port):
    """{PR character_status id: the critical rate of the character's start record}."""
    out = {}
    for i, c in enumerate(port.mod.characters()):
        pid = port.idm.character(i)
        if pid is not None:
            out[str(pid)] = port.mod.data[port.mod.img.offsets("CharProp")[i][0] + 20]
    return out


def laid_over(base, more):
    """base with more's values, dictionaries joined."""
    out = dict(base)
    for k, v in more.items():
        out[k] = laid_over(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def drop_rate(monster):
    """The two bits of a monster's record that say how often it leaves something, and guard what it carries (3: always)."""
    return monster.drop_rate


ATTACKS, RECORD = 0xC0, 6


def attack_records(data, rip):
    """The six bytes of every attack: time and targets, power, hit rate (80: not on bosses), effect (80: one hit), element, MP."""
    at = rip.span("attackProperties")[0]
    return [bytes(data[at + RECORD * k:at + RECORD * (k + 1)]) for k in range(ATTACKS)]


def attack_rows(port, copies=None):
    """{PR ability: the SNES attack it is}, with the rows made for spell lists, weapons and commands."""
    out = {port.spell_row(slot): slot for slot in range(ATTACKS)}
    out.update({row: slot for (_, slot), row in getattr(port, "learned_ids", {}).items()})
    casts = getattr(port, "cast_ids", {})
    out.update({casts[i.id]: i.equip["spellCast"] for i in port.mod.items() if i.id in casts})
    out.update(copies or {})
    out.pop(None, None)
    return out


def evasion(port, copies, sure=SURE):
    """How the monsters evade, and which spells ask for it only once or land once whatever they do."""
    records, rows = attack_records(port.mod.data, port.mod.rip), attack_rows(port, copies)
    monsters = {port.monster_row(m.id): [*m.defense[:2], *m.magic_defense[:2]] for m in port.mod.monsters()}
    return {"monsters": {str(row): v for row, v in sorted(monsters.items(), key=lambda x: x[0] or 0) if row},
            "one_try": sorted(row for row, slot in rows.items() if records[slot][3] & 0x80),
            "sure_spells": sorted(row for row, slot in rows.items() if any(slot in r for r in sure)),
            "boss_once": sorted(row for row, slot in rows.items() if any(slot in r for r in sure) and records[slot][2] & 0x80)}


def mixed(port, rules):
    """{PR party: what its monsters are put together from}."""
    monsters, out = port.mod.monsters(), {}
    items = port.mod.img.read("monsterItems")
    triples = port.mod.img.read("monsterAttackDefense")
    for battle, r in rules.items():
        of = [monsters[i].props for i in r["monsters"]]
        carries = [[port.content_of_item(row.get(f"drop{k}", 255)) or 0 for k in (1, 2, 3, 4)] for row in items[:r["carries"]]]
        times, odds, index = r["strong"]
        t = triples[index]
        out[str(party(battle))] = {"scripts": [p["script"] for p in of], "counters": [p["counter"] for p in of if p["counter"]],
                                   "carries": carries, "strong": [times, odds, [t["multiplier"], t["percent"], t["base"]]]}
    return out


def party(battle):
    """The PR's monster_party of a battle of the ROM."""
    return battle + 1


def tally(port, r):
    """combat.json's "battle_tally": the weapons as PR rows."""
    out = {}
    for item, sign in r["attack"].items():
        row = port.idm.item(item)
        if not row or row[0] != "weapon":
            port.skip(f"battle rules: item {item:02X}, as strong as the battles won, is no PR weapon")
        else:
            out[str(row[1])] = sign
    return {**r, "attack": out}


def settings(port, rules):
    """combat.json's part of the battle: {"ff4_battle": ..[, "switch_rows": .., "command_lists": ..]}, {} when the mod names no
    battle rules."""
    if not rules:
        return {}
    wrong = proven(port.mod.data, rules.get("proof", {}))
    if wrong:
        raise ValueError(f"the mod's battle rules were read from another version of its ROM: {', '.join(wrong)} differ")
    species = species_of_bits(port)

    def items(ids):
        found = [port.content_of_item(i) for i in ids]
        for i, c in zip(ids, found):
            if not c:
                port.skip(f"battle rules: item {i:02X} has no PR row")
        return sorted({c for c in found if c})

    def kinds(bits):
        return sorted(species[b] for b in bits if b in species)

    out = {}
    if rules.get("hit_limit"):
        out["hit_limit"] = rules["hit_limit"]
    if rules.get("fight") is not None:
        r = rules["fight"]
        fight = {"critical_rates": critical_rates(port)}
        for key in ("critical_bonus", "critical_two_weapons"):
            if r.get(key):
                fight[key] = r[key]
        if r.get("critical_doublers"):
            fight["critical_doublers"] = items(r["critical_doublers"])
        if r.get("fixed_items"):
            fight["fixed_items"] = {str(c): n for i, n in r["fixed_items"].items() for c in items([i])}
        if r.get("pierce"):
            fight["pierce"] = [{"weapon": items(p["weapon"]), "species": (kinds([p["type"]]) or [0])[0], "shift": p["shift"]}
                               for p in r["pierce"]]
        if r.get("sure"):
            fight["sure"] = {str(k): v for k, v in r["sure"].items()}
        out["fight"] = fight
    if rules.get("sweeps"):
        out["sweeps"] = {str(k): {**v, "spares": kinds(v.get("spares", ()))} for k, v in rules["sweeps"].items()}

    def gear(of):
        return {**of, "held": {str(slot): items(ids) for slot, ids in of["held"].items()} if isinstance(of["held"], dict) else items(of["held"])}

    monsters = [(port.monster_row(m.id), drop_rate(m)) for m in port.mod.monsters()]
    if rules.get("swings"):
        out["swings"] = rules["swings"]
    if rules.get("steal"):
        r = rules["steal"]
        out["steal"] = {**r, "nothing": sorted({row for row, rate in monsters if row and rate == 3}),
                        **{k: gear(r[k]) for k in ("slots", "mug") if k in r}}
    if rules.get("rewards"):
        r = rules["rewards"]
        out["rewards"] = {k: gear(r[k]) for k in ("gil", "experience") if k in r}
        if "drops" in r:
            d = r["drops"]
            out["rewards"]["drops"] = {**d, "rates": {str(row): d["rates"][rate] for row, rate in monsters if row}, "twice": gear(d["twice"])}
    if rules.get("mixed"):
        out["mixed"] = mixed(port, rules["mixed"])
    if rules.get("late"):
        out["late"] = {str(party(battle)): ticks for battle, ticks in rules["late"].items()}
    if rules.get("opening"):
        out["opening"] = [{"ability": port.spell_row(o["attack"]), **{k: v for k, v in o.items() if k != "attack"}} for o in rules["opening"]]
    if rules.get("pass_turn"):
        out["pass_turn"] = rules["pass_turn"]
    result = {"ff4_battle": out}
    if rules.get("tally"):
        result["battle_tally"] = tally(port, rules["tally"])
    if rules.get("any_gear"):
        r = rules["any_gear"]
        users = {port.idm.item(i): who for i, who in r.get("users", {}).items()}
        result["any_gear"] = {**r, "worn": items(r["worn"]), "users": {str(row[1]): who for row, who in users.items() if row and row[0] == "item"}}
    copies = {}
    if rules.get("rows"):
        rows = BattleRows(port, rules.get("sure_attacks", SURE))
        result["ff4_battle"] = laid_over(out, rows.of(rules["rows"]))
        copies = rows.copies
        if rows.switches:
            result["switch_rows"] = rows.switches
        result["command_lists"] = {"by_job": rows.by_job}
    if rules.get("evasion"):
        result["ff4_battle"].update(evasion(port, copies, rules.get("sure_attacks", SURE)))
    return result
