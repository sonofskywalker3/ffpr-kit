"""FF VI for the ROM judge: a battle in the ROM's own memory, one attack in it, what it did.

    game = Game(rom_path)                      # vanilla or any hack that kept the battle's entry points
    game.attacks([Attack(spell=0x9F, by=Unit(level=50, magic=15), on=Unit(mdef=90), targets=4)])
      -> [Outcome(damage=(low, high), heal=None, error=None)]      # per target, over the dice

The battle is made by the ROM: its own start-up (C2/000C) loads the party from the save data and a formation's monsters,
so whatever a hack keeps in battle memory is there; then the two units get the asked stats. The attack is the ROM's own
turn (C2/13D3) with the command and spell written where the menu or a monster's script puts them. Every attack hits: the
hit roll's routine, found where the attack calls it (C2/33BA; hacks move it), answers yes. The dice are one number for a
whole run, in place of the ROM's table of random bytes or of the routine a hack put there (C2/4B5A says which); DICE has
the ones that give the range without a critical hit.

The places are vanilla's (PLACES). In each ROM they are found by their code (locate): the Japanese game's and its hacks'
sit a few bytes off, and a hack that moved its tables says where in the code that reads them. A place no code looks like is
refused, not judged wrongly.
"""
import os
import struct
from dataclasses import dataclass

import prdata as P

from .run import Job, Rom

PLACES = {                                   # {what: vanilla's place in the ROM}
    "start": 0x02000C, "started": 0x020019,  # the battle program; its first frame: everything is loaded
    "turn": 0x0213D3, "acted": 0x021401,     # a unit's action (X: who); its command is done
    "struck": 0x0262EF,                      # after each strike: the damage and healing so far, for the numbers on screen
    "hit": 0x0233BA,                         # JSR to the hit roll
    "animate": 0x026411,                     # the wait for the battle's pictures (bank C1): nothing to wait for
    "random": 0x024B5A,                      # a random byte
    "spells": 0x025730, "formations": 0x023155, "monsters": 0x022D25,   # LDA table,X: the tables' addresses are its operand
    "party": 0x022F96,                       # CMP $1A6D: the number of the party that fights, at its operand
}
WINDOW, REACH = 32, 0x600                    # how much code a place is known by, and how far off it is looked for
PICTURES = 0xC10000                          # the battle's pictures (JSL), which a hack also calls past "animate"
SOUND = 0xC50004                             # the sound program (JSL): songs sent to a chip that isn't here
RANDOM_TABLE = (0x00FD00, 256)
DICE = (8, 32, 143, 255)                     # both ends of the two ways a die is used: byte | $E0, and byte x n / 256; under 8
                                             # is a critical hit in vanilla (C2/3400)

FORMATION_COUNT, FORMATION_SIZE = 576, 15
CHARACTER_SIZE, CHARACTERS, PARTY = 37, 0x1600, 0x1850
PARTY_SIZE = 4
HP, MP, MAX_HP, MAX_MP = 0x3BF4, 0x3C08, 0x3C1C, 0x3C30
FIGHT, MAGIC = 0x00, 0x02
STEPS_WALKED = 0x1866                        # three bytes, of the save data
MONSTER_SIZE, MONSTER_COUNT = 32, 384
HUMAN, UNDEAD, NO_DEATH = 0x10, 0x80, 0x04   # a monster's bytes $12, $12 and $13
# a unit's states, by name: (address, bit); the address is indexed by the unit
STATES = {"berserk": (0x3EE5, 0x10), "shell": (0x3EF8, 0x20), "safe": (0x3EF8, 0x40), "morph": (0x3EF9, 0x08),
          "defend": (0x3AA1, 0x02), "back": (0x3AA1, 0x20)}
STATUS = (0x3EE4, 0x3EE5, 0x3EF8, 0x3EF9)    # and any of the 32 statuses by its number
RELICS = {"earring": (0x3C44, 0x02), "armlet": (0x3C44, 0x01)}


@dataclass(frozen=True)
class Unit:
    level: int = 30
    vigor: int = 40
    magic: int = 40
    stamina: int = 0
    defense: int = 0
    mdef: int = 0
    hp: int = 9000
    max_hp: int = 9999
    states: tuple = ()       # names of STATES or RELICS, or a status's number
    actor: int = None        # a character (0 Terra .. 13 Umaro); None: a monster
    weapon: int = 0xFF       # a character's right hand, an item
    attack: int = None       # a monster's Battle Power (None: the formation's own)
    monster: int = None      # this monster of the ROM's (its elements, its flags) in place of any other
    weak: int = 0            # elements (the ROM's bits) that count double on a character; half: at half
    half: int = 0


@dataclass(frozen=True)
class Attack:
    spell: int
    by: Unit
    on: Unit
    targets: int = 1         # how many units it is aimed at, all like `on`
    command: int = MAGIC


@dataclass
class Outcome:
    damage: tuple = None     # (low, high) over the dice, of the unit hit hardest by one strike; None: none
    heal: tuple = None
    strikes: int = 0         # the most strikes any of the dice gave
    error: str = None
    rolls: tuple = ()        # for each die: (damage, heal), None for none, of the first strike


def locate(data, name="the ROM"):
    """{what: where} PLACES are in a ROM: the code there, or the code near there most like vanilla's."""
    with open(P.VANILLA_ROM, "rb") as f:
        plain = f.read()
    plain = plain[0x200:] if len(plain) % 0x8000 == 0x200 else plain
    out = {}
    for what, at in PLACES.items():
        back = 0 if what == "start" else 12
        want = plain[at - back:at - back + WINDOW]

        def like(x):
            return sum(a == b for a, b in zip(want, data[x - back:x - back + WINDOW]))
        here = like(at)
        if here < WINDOW * 3 // 4:            # not there as it was: look around
            first, second = sorted(((like(x), -abs(x - at), x) for x in range(at - min(REACH, at & 0xFFFF), at + REACH)), reverse=True)[:2]
            if first[0] < WINDOW // 2 or first[0] - second[0] < WINDOW // 4:
                raise ValueError(f"{name}: no code like vanilla's C{at >> 16:X}/{at & 0xFFFF:04X} ({what}): this hack rewrote a place "
                                 "the judge starts from")
            at = first[2]
        if what == "hit" and data[at] != 0x20 or what in ("spells", "formations", "monsters") and data[at] != 0xBF \
                or what == "party" and data[at] != 0xCD:
            raise ValueError(f"{name}: C{at >> 16:X}/{at & 0xFFFF:04X} ({what}) isn't the instruction the judge reads")
        out[what] = at
    return out


class Game:
    def __init__(self, path, formation=None):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        if len(self.data) % 0x8000 == 0x200:
            self.data = self.data[0x200:]
        self.at = locate(self.data, os.path.basename(path))
        self.mapper = "exhirom" if len(self.data) > 0x400000 else "hirom"
        self.spells, self.formations, self.monsters = (self._table(self.at[t]) for t in ("spells", "formations", "monsters"))
        hit, roll = self.at["hit"], self.at["random"]
        stubs = {SOUND: "rtsl", PICTURES: "rtsl", **dict.fromkeys(self._run_at("animate"), "rts"),
                 **{a & 0xFF0000 | self.data[hit + 1] | self.data[hit + 2] << 8: "clc" for a in self._run_at("hit")}}
        code, table = self.data[roll:roll + 9], None
        if code[5:] == bytes.fromhex("BF00FDC0"):       # LDA $C0FD00,X, the table others read too
            table = RANDOM_TABLE
        else:
            far = next((i for i in (5, 1) if code[i] == 0x22), None)   # a hack's JSL to its own
            if far is None:
                stubs.update(dict.fromkeys(self._run_at("random"), "rng"))
            else:
                stubs[code[far + 3] << 16 | code[far + 2] << 8 | code[far + 1]] = "rngl"
        self.rom = Rom(path, self.mapper, stubs=stubs, random_table=table)
        self.formation = self._formation() if formation is None else formation
        self._battles, self._with = {}, {}
        self._monster_magic = None

    def _run_at(self, what):
        """The addresses a place runs at: in bank C2, and in a second copy of that bank a hack carries on in."""
        at = self.at[what]
        code = self.data[at:at + WINDOW]
        return [0xC00000 | at] + [b if b >= 0x400000 else 0xC00000 | b for b in range(at & 0xFFFF, len(self.data), 0x10000)
                                  if b != at and self.data[b:b + WINDOW] == code]

    def _word(self, at):
        return self.data[at] | self.data[at + 1] << 8

    def _table(self, at):
        """The place in the file of the table the LDA long,X at `at` reads."""
        a = int.from_bytes(self.data[at + 1:at + 4], "little")
        return (a & 0x3FFFFF) + (0x400000 if self.mapper == "exhirom" and a < 0x800000 else 0)

    def _formation(self):
        """The first formation with one ordinary monster in it."""
        for f in range(1, FORMATION_COUNT):
            r = self.data[self.formations + FORMATION_SIZE * f:self.formations + FORMATION_SIZE * (f + 1)]
            if r[1] and not r[1] & r[1] - 1:
                return f
        raise ValueError("no formation of one monster")

    def formation_of(self, monster):
        """A formation that monster is in, or None."""
        for f in range(FORMATION_COUNT):
            r = self.data[self.formations + FORMATION_SIZE * f:self.formations + FORMATION_SIZE * (f + 1)]
            if any(r[1] >> k & 1 and (r[2 + k] | (r[14] >> k & 1) << 8) == monster for k in range(6)):
                return f
        return None

    def _monsters_of(self, formation):
        r = self.data[self.formations + FORMATION_SIZE * formation:self.formations + FORMATION_SIZE * (formation + 1)]
        return [r[2 + k] | (r[14] >> k & 1) << 8 for k in range(6) if r[1] >> k & 1]

    def _record(self, monster):
        return self.data[self.monsters + MONSTER_SIZE * monster:self.monsters + MONSTER_SIZE * (monster + 1)]

    def is_human(self, on, targets=1):
        """Whether a target has the human flag: every character does, a monster by its record."""
        if on.actor is not None:
            return True
        who = on.monster if on.monster is not None else self._monsters_of(self._many(Attack(0, on, on, targets)))[0]
        return bool(self._record(who)[0x12] & HUMAN)

    def monster_like(self, human):
        """An ordinary monster, human or not: no undead, no boss, nothing about elements, no status of its own."""
        for m in range(MONSTER_COUNT):
            r = self._record(m)
            if bool(r[0x12] & HUMAN) == human and not r[0x12] & UNDEAD and not r[0x13] & NO_DEATH and not any(r[0x17:0x1A]) \
                    and not any(r[0x1B:0x1F]) and self.formation_of(m) is not None:
                return m
        raise ValueError(f"no ordinary {'human' if human else 'monster'} in a formation")

    def _save(self, leader, weapon):
        """The save data the battle is loaded from: the leader and three others, nothing worn but the weapon."""
        ram = {self._word(self.at["party"] + 1): b"\1", 0x1D4D: b"\0\0", 0x1EDE: b"\xff\xff"}
        for i in range(16):
            c = bytearray(CHARACTER_SIZE)
            c[0] = c[1] = i
            c[2:8] = bytes([0x80 + i] * 6)
            c[8] = 30
            struct.pack_into("<HHHH", c, 9, 5000, 5000, 900, 900)
            c[0x16:0x1A] = bytes([FIGHT, MAGIC, 1, 0xFF])
            c[0x1A:0x1E] = bytes([40] * 4)
            c[0x1E:0x25] = b"\xff" * 7
            if i == leader:
                c[0x1F] = weapon
            ram[CHARACTERS + CHARACTER_SIZE * i] = bytes(c)
        party = bytearray(16)
        for slot, who in enumerate([leader] + [i for i in range(14) if i != leader][:3]):
            party[who] = 0x41 | slot << 3
        ram[PARTY] = bytes(party)
        return ram

    def _start(self, keys):
        """The memory of a battle just begun, for each (leader, weapon, formation) not made yet."""
        new = [k for k in dict.fromkeys(keys) if k not in self._battles]
        jobs = [Job(0xC00000 | self.at["start"], {**self._save(k[0], k[1]), 0x11E0: struct.pack("<H", k[2])}, [(0, 0x20000)], stop=self._run_at("started"), steps=3000000)
                for k in new]
        for k, a in zip(new, self.rom.run(jobs) if jobs else []):
            if a.error:
                raise RuntimeError(f"{os.path.basename(self.path)}: its battle doesn't start: {a.error}")
            self._battles[k] = a.read[0]

    def monster_magic(self):
        """What a monster's Magic is multiplied by as the battle loads it: 3/2 in vanilla, 1 in a hack that took it out."""
        if self._monster_magic is None:
            key = (0, 0xFF, self.formation)
            self._start([key])
            ram = self._battles[key]
            at = next(i for i in range(8, 20, 2) if ram[0x3AA0 + i] & 1)
            who = ram[0x1FF9 + at] | ram[0x1FFA + at] << 8
            own = self._record(who)[7]
            self._monster_magic = 1.0 if ram[0x3B41 + at] == own else 1.5
        return self._monster_magic

    def _unit(self, at, u):
        """The memory of unit `at` with u's stats, over what the battle's start left."""
        monster = at >= 8
        magic = min(255, int(u.magic * self.monster_magic())) if monster else u.magic
        ram = {0x3B18 + at: [u.level], 0x3B2C + at: [min(255, u.vigor if monster else 2 * u.vigor)], 0x3B40 + at: [u.stamina],
               0x3B41 + at: [magic], 0x3BB8 + at: [u.defense, u.mdef], HP + at: struct.pack("<H", u.hp),
               MAX_HP + at: struct.pack("<H", u.max_hp), MP + at: struct.pack("<H", 9000), MAX_MP + at: struct.pack("<H", 9000),
               0x3EE4 + at: [0, 0], 0x3EF8 + at: [0, 0]}
        if u.monster is None:
            ram.update({0x3BCC + at: [0, 0], 0x3BE0 + at: [u.weak, u.half]})
        if monster and u.attack is not None:
            ram[0x3B68 + at] = [u.attack, u.attack]
        return ram

    def _job(self, a, die, base):
        ram = self._battles[base]
        monsters = [i for i in range(8, 20, 2) if ram[0x3AA0 + i] & 1]
        by = monsters[0] if a.by.actor is None else 0
        side = monsters if a.on.actor is None else [i for i in range(0, 8, 2) if i != by]
        if a.on.monster is not None:
            side = [i for i in side if ram[0x1FF9 + i] | ram[0x1FFA + i] << 8 == a.on.monster] or side
        # the whole side is like the target: an attack that picks for itself may hit any of them
        over = {}
        whole = side + [by] if by < 8 and side[0] < 8 else side       # (a whole party is the caster too)
        bits = sum(1 << at // 2 if at < 8 else 0x100 << (at - 8) // 2 for at in whole[:a.targets])
        for at in side:
            over.update(self._unit(at, a.on))
        over.update(self._unit(by, a.by))
        for at, u in [(t, a.on) for t in side] + [(by, a.by)]:
            for name in u.states:
                where, bit = (STATUS[name // 8], 1 << name % 8) if isinstance(name, int) else (STATES.get(name) or RELICS[name])
                have = over.get(where + at)
                if have is not None:
                    have[0] |= bit
                elif where & 1 and over.get(where - 1 + at) is not None:
                    over[where - 1 + at][1] |= bit
                else:
                    over[where + at] = [ram[where + at] | bit]
        spell = 0xFF if a.command == FIGHT else a.spell
        over.update({0xB5: [a.command, spell], 0xB8: struct.pack("<H", bits), 0x3A30: struct.pack("<H", bits),
                     0x3A7A: [a.command, spell], 0x3A70: [0]})
        return Job(0xC00000 | self.at["turn"], over, random=[die], x=by, stop=self._run_at("acted")), side

    def attacks(self, attacks, dice=DICE, steps_walked=0):
        """Each attack's Outcome over the dice, by a party that walked so many steps."""
        attacks = list(attacks)
        key = lambda a: next(((u.actor, u.weapon) for u in (a.by, a.on) if u.actor is not None), (0, 0xFF)) + (self._many(a),)
        keys = [key(a) for a in attacks]
        self._start(keys)
        out = [None] * len(attacks)
        for base in dict.fromkeys(keys):
            jobs, about = [], []
            for i, a in enumerate(attacks):
                if keys[i] != base:
                    continue
                for die in dice:
                    job, side = self._job(a, die, base)
                    jobs.append(job)
                    about.append((i, side))
            self.rom.ram = {0: self._battles[base], STEPS_WALKED: struct.pack("<I", steps_walked)[:3]}
            results = {}
            for (i, side), r in zip(about, self.rom.run(jobs, capture={a: [(0x33D0, 40)] for a in self._run_at("struck")})):
                results.setdefault(i, []).append((side, r))
            for i, runs in results.items():
                out[i] = self._outcome(runs)
        self.rom.ram = {}
        return out

    def _many(self, a):
        """The formation for an attack: one with the monster asked for, or with enough of them when it is aimed at several."""
        if a.on.monster is not None:
            f = self._with.setdefault(a.on.monster, self.formation_of(a.on.monster))
            if f is not None:
                return f
        if a.on.actor is not None or a.targets < 2:
            return self.formation
        for f in range(1, FORMATION_COUNT):
            r = self.data[self.formations + FORMATION_SIZE * f:self.formations + FORMATION_SIZE * (f + 1)]
            if bin(r[1] & 0x3F).count("1") >= a.targets:
                return f
        return self.formation

    @staticmethod
    def _outcome(runs):
        first, strikes, error = [], 0, None
        for side, r in runs:
            error = error or r.error
            strikes = max(strikes, len(r.captured))
            v = struct.unpack("<20H", r.captured[0][0]) if r.captured else (0xFFFF,) * 20
            first.append(tuple(max((v[k + i // 2] for i in side if v[k + i // 2] != 0xFFFF), default=None) for k in (0, 10)))
        span = lambda k: (min(v), max(v)) if (v := [f[k] for f in first if f[k] is not None]) else None  # noqa: E731
        return Outcome(span(0), span(1), strikes, error, tuple(first))
