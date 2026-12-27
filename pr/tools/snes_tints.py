"""What FF VI's color commands (50-57, 60, 61) do to a room's colors, and the one color the remaster can lay over the room
to show the same.

The SNES changes the palettes themselves, a step at a time: a scene that gets dark runs `50 9F` 31 times. The remaster's
scripts have `ColorFade`: one color with a strength, laid over the room behind the people. So a translated scene keeps
track of what each palette color has become (`Colors`, the ROM's own arithmetic) and shows the overlay that comes closest
(`Colors.overlay`): a black room is black at full strength, a dusk is a weak blue, colors put back are no overlay at all.
A change to a few palettes only (a lamp, a door, the water) shows nothing: the overlay always covers the whole room.

The byte of 50 (the room), 51 (some of its colors), 52 and 53 (the people, the same two) is `oooRGBii` (C0/A70B): the
operation, which of red, green and blue, and how far (4, 8, 16 or 31 of 31). The operations 4 and up turn the amounts round
(31 minus them), so a part it doesn't name stays as it is there too:
  1  each named part one step up, as far as the amount        3  one step back down to the room's own color
  4  each named part one step down, as far as 31 - the amount 6  one step back up to the room's own color
  2  everything white at once                                 5  down by 31 - the amount + 4 at once (BC: black)
  0, 7  the room's own colors, all of them
`54` ends what 55-57 do and leaves the palettes alone. `56` / `57` (C0/102B, C0/103D) add a color to the room's layers, or
take it away, growing by itself over some frames until the next one takes it back. `61` (C0/AA3D) shows the room's own colors
in one color: `07` gray, `03` yellow.
"""
import functools

STEPS = 32                                         # a color part goes 0-31
OWN = tuple(range(STEPS))                          # what each value of a part has become: itself
PLAIN = (OWN, OWN, OWN)                            # red, green, blue
AMOUNTS = (4, 8, 16, 31)
COLORS = 128                                       # the room's half of the palettes; the other half is the people's
WHOLE = range(0x04, 0x78)                          # what 50 changes (C0/A5FD)
ROOM = range(0x04, 0x70)                           # the palettes rooms are drawn with
# how much a value counts for the fit: how often the original's room palettes have it (dark ones five times as often)
WEIGHT = tuple(1 / (1 + (v / 10) ** 2) for v in range(STEPS))
FAINTEST = 10                                      # an overlay weaker than this (of 255) isn't worth a command
BACKGROUND = ("tint_bg", "tint_bg_range", "color_range", "color_add", "color_sub")
PEOPLE = ("tint_sprites", "tint_sprite_range")
COMMANDS = BACKGROUND + PEOPLE + ("bg_palette", "colors_reset")
ENDS_THE_FRAME = ("tint_bg", "tint_bg_range") + PEOPLE   # the event goes on in the next frame (C0/9B70)


def flags(byte):
    """(red, green, blue) as 55, 56 and 57 name them: bits 5, 6 and 7."""
    return bool(byte & 0x20), bool(byte & 0x40), bool(byte & 0x80)


@functools.lru_cache(maxsize=None)
def tinted(ramp, byte):
    """What a color's three parts have become after one tint command, from what they had."""
    how = byte >> 5
    named = byte & 0x10, byte & 0x08, byte & 0x04
    out = []
    for part, name in zip(ramp, named):
        amount = AMOUNTS[byte & 3] if name else 0
        if how >= 4:
            amount ^= 0x1F
        change = {1: lambda own, now: now + (now < amount), 2: lambda own, now: 31, 3: lambda own, now: now - (now > own),
                  4: lambda own, now: now - (now > amount), 5: lambda own, now: max(0, now - amount - 4),
                  6: lambda own, now: now + (now < own)}.get(how, lambda own, now: own)
        out.append(tuple(change(own, now) for own, now in enumerate(part)))
    return tuple(out)


NOTHING = (0, 0, 0, 0)


@functools.lru_cache(maxsize=None)
def closest(ramp):
    """(red, green, blue, strength), each 0-255: the color to lay over a room so that its colors look most like `ramp`.
    An overlay of strength a makes a part v into (1 - a) v + a K, so what is looked for is one a and a K per part."""
    total = sum(WEIGHT)
    middle = sum(w * v for v, w in enumerate(WEIGHT)) / total
    means = [sum(w * p for p, w in zip(part, WEIGHT)) / total for part in ramp]
    best = None
    for strength in range(256):
        a = strength / 255
        adds = [min(31 * a, max(0.0, mean - (1 - a) * middle)) for mean in means]
        miss = sum(w * (p - (1 - a) * v - add) ** 2 for part, add in zip(ramp, adds)
                   for v, (p, w) in enumerate(zip(part, WEIGHT)))
        if best is None or miss < best[0] - 1e-9:
            best = miss, strength, adds
    _, strength, adds = best
    if strength < FAINTEST:
        return NOTHING
    return (*(min(255, round(add / (strength / 255) * 255 / 31)) for add in adds), strength)


class Colors:
    """The room's palettes at one point of a scene. Never changed: `after` gives the next one."""

    def __init__(self, ramps=(PLAIN,) * COLORS, light=None):
        self.ramps = ramps                         # per palette color: what each value of its three parts shows as
        self.light = light                         # 56 / 57: (add or not, the flags, 0-31), or None

    def __eq__(self, other):
        return isinstance(other, Colors) and (self.ramps, self.light) == (other.ramps, other.light)

    def __hash__(self):
        return hash((self.ramps, self.light))

    def _set(self, colors, change):
        ramps = list(self.ramps)
        for c in colors:
            if 0 <= c < COLORS:
                ramps[c] = change(ramps[c])
        return Colors(tuple(ramps), self.light)

    def after(self, ins):
        """The palettes after one event instruction (anything but a color command: these)."""
        n, a = ins.name, ins.args
        if n in ("tint_bg", "tint_bg_range"):
            byte = a["tint"]
            colors = WHOLE if n == "tint_bg" else range(a["first"], a["last"] + 1)
            if byte >> 5 in (0, 7):                # C0/1344 puts back all of them, whatever colors it names
                colors = range(COLORS)
            return self._set(colors, lambda ramp: tinted(ramp, byte))
        if n == "color_range":                     # from the room's own colors: a gray room is the one it is right for
            shown = tuple(OWN if a["color"] >> bit & 1 else (0,) * STEPS for bit in range(3))
            return self._set(range(a["first"], a["last"] + 1), lambda _: shown)
        if n == "bg_palette" and a["layer"] < COLORS // 16:      # another palette in this one's place, as it is (C0/A9FA)
            return self._set(range(a["layer"] * 16, a["layer"] * 16 + 16), lambda _: PLAIN)
        if n in ("color_add", "color_sub"):
            light = None if self.light else (n == "color_add", flags(a["v"]), (a["v"] & 7) * 4 + 3)
            return Colors(self.ramps, light)
        if n == "colors_reset":
            return Colors(self.ramps)
        return self

    def room(self):
        """What most of the room's colors have become; its own colors when no change holds for more than half of them."""
        counts = {}
        for c in ROOM:
            if c % 16:                             # a palette's first color is the see-through one
                counts[self.ramps[c]] = counts.get(self.ramps[c], 0) + 1
        ramp, n = max(counts.items(), key=lambda kv: kv[1])
        return ramp if n * 2 > sum(counts.values()) else PLAIN

    def overlay(self):
        """(red, green, blue, strength) of the ColorFade that shows these colors."""
        ramp = self.room()
        if self.light:
            adds, named, level = self.light
            ramp = tuple(tuple(min(31, p + level) if adds else max(0, p - level) for p in part) if on else part
                         for part, on in zip(ramp, named))
        return closest(ramp)


OWN_COLORS = Colors()


def restores(ins):
    """True for a command that gives the room its own colors back, or some of the way: what it shows doesn't hang on what
    was shown before."""
    how = ins.args.get("tint", 0xFF) >> 5
    return ins.name == "colors_reset" or how in (0, 7) and ins.name in ("tint_bg", "tint_bg_range") \
        or how in (3, 6) and ins.name == "tint_bg"


def steady(overlays):
    """True when the overlays go from the first to the last without turning back on the way: one fade shows them all."""
    end, near = overlays[-1], 256
    for o in overlays:
        # what an overlay adds counts, so a faint one's color doesn't
        far = max(abs(o[3] - end[3]), *(abs(a * o[3] - b * end[3]) / 255 for a, b in zip(o[:3], end)))
        if far > near + 12:
            return False
        near = min(near, far)
    return True


def after_routine(code, entry, colors, mode="field", depth=4):
    """The palettes after a called routine, run from `entry` to its return as if none of its branches were taken."""
    off, loops = entry, []
    for _ in range(4000):
        ins = code.get((off, mode))
        if ins is None or ins.flow in ("end", "choice"):
            break
        nxt = off + ins.size
        if ins.name == "repeat":
            loops.append([nxt, ins.args["count"]])
        elif ins.name == "repeat_end" and loops:
            loops[-1][1] -= 1
            if loops[-1][1] > 0:
                nxt = loops[-1][0]
            else:
                loops.pop()
        elif ins.name in ("call", "call_times") and depth:
            for _ in range(ins.args.get("count", 1)):
                colors = after_routine(code, ins.args["event"], colors, mode, depth - 1)
        else:
            colors = colors.after(ins)
        off = nxt
    return colors


def light_seconds(byte, frame=1 / 60):
    """How long 56 or 57 takes to grow to its color, or to go again (C0/1055: eighths of a step a frame)."""
    return ((byte & 7) * 4 + 3) * 8 / (1, 2, 4, 4)[byte >> 3 & 3] * frame
