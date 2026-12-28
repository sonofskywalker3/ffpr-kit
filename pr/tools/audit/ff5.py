"""FF V for the audits. The column audit's: a ROM's monster records by the PR row each stands for (columns.Rows of the
`monster` table). And `damage`: every weapon, monster, spell and command of a port judged by the mod's own ROM.

A monster's record here: its stats, its picture, its four items, each a word, in the order of WORDS, so that a finding's
"word 6" is WORDS[3] (field_name)."""
import re

from . import columns

STATS = ("attack", "attack_mult", "creature_type", "defense", "element_absorb", "element_immune", "element_weak", "evade",
         "exp", "gil", "hp", "level", "magic", "mdefense", "mevade", "mp", "speed", "status1", "status2", "status3",
         "status4", "status_immune1", "status_immune2", "status_immune3")
WORDS = STATS + ("picture",)
# a column of the battle's cursor, which a pattern in 30 of 364 rows ties to anything
SKIP = ("cursor_x_position", "cursor_y_position", "battle_effect_asset_id")


def monsters(game, ids):
    """{PR row: bytes} of a ROM's monsters (an ff5snes.Game, its id map)."""
    out = {}
    for m in game.monsters():
        if ids.monster(m.id) is not None:
            words = [m.props[k] & 0xFFFF for k in STATS] + [int.from_bytes(m.gfx[:2], "little")]
            out.setdefault(ids.monster(m.id), b"".join(w.to_bytes(2, "little") for w in words))
    return out


def field_name(finding):
    """The record's name for the field a finding is about: "hp" for "word 20", "status3 bit 3" for "byte 38 bit 3"."""
    m = re.match(r"(?:byte|word) (\d+)(.*)", finding["detail"]["field"])
    return WORDS[int(m.group(1)) // 2] + m.group(2) if m else finding["detail"]["field"]


def audit(vanilla, mod, ids):
    """The column audit of a port's monsters. vanilla: the game's ROM (ff5snes.Game); mod: port -> its seed's."""
    def rows(port):
        return [columns.Rows("monster", monsters(vanilla, ids), monsters(mod(port), ids), skip=SKIP)]
    return columns.audit(rows)


def damage(rom, plain):
    """audit(port): what every weapon, monster, spell, item and command of the port does against what the mod's own ROM makes
    of it, by running the ROM's battle code (romjudge.attacks_ff5; a dozen seconds a port).

      differs   a fight ends otherwise with the port's data, or a fighter starts one with other numbers
      unknown   the mod changed something the port's rows have no words for

    rom(port): the port's SNES ROM, a file; plain(): the plain game's. None for either: a finding, not a clean audit."""
    from .model import finding

    def run(port):
        from romjudge import attacks_ff5 as A
        image, vanilla = rom(port), plain()
        if image is None or vanilla is None:
            return [finding("damage", "no-rom", "mod" if image is None else "plain", "high",
                            f"the {'port' if image is None else 'plain game'}'s ROM isn't on this machine: no attack was judged")]
        return [finding("damage", v.what, f"{v.kind}:{v.id:02X}", "high" if v.what == "differs" else "medium",
                        f"{v.kind} {v.id:02X} {v.name}: {'' if v.ratio is None else f'x{v.ratio:.2f}: '}{v.text}", kind=v.kind, id=v.id)
                for v in A.compare(image, port, A.plain_rom(vanilla)) if v.what in ("differs", "unknown")]
    return run
