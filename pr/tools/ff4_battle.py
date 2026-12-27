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
                          "spares": [creature bit..]}}}

Items are SNES item ids, creature bits the SNES's (0x80 = the undead); abilities are the PR's (the commands' own rows).
"""
from collections import Counter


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


def settings(port, rules):
    """The "ff4_battle" block, or None when the mod names no battle rules."""
    if not rules:
        return None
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
    return out
