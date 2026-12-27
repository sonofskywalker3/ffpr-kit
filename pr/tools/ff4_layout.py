"""Where an FF IV (SNES, US) ROM keeps its tables, asked of the ROM's own code.

A mod moves tables into added banks, gives item ids new ranges or puts a hook in front of a load. Vanilla's addresses
then still hold bytes, vanilla's old ones, and a reader that trusts them reads plausible nonsense without an error. So
nothing here is assumed: each table is found by running the game's own loader (snes_cpu) or by reading the operand of
the instruction that uses it, at vanilla's code addresses. Vanilla's ROM gives vanilla's layout through the same code.

    import ff4_layout
    ff4_layout.MapLayouts(data).cells(index, msb, under)     # a room's picture: 32 rows of 32 cells
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import snes_cpu  # noqa: E402
import snes_disasm as D  # noqa: E402

# DecodeSubTilemap (field/tilemap.asm): A = the layout byte of the map's properties; from here to the copy loop it
# works out the pointer ($3D), its bank ($06) and the length ($40) from the map's layout bit ($0FE5) and $1701, the
# world the map belongs to (0 overworld, 1 underground and moon: maps 256 and up)
ROOM_LAYOUT = (0x00FC32, 0x00FC98)


def unpack_cells(data, at, count=1024):
    """The RLE of a room layout: a byte with bit 7 set repeats its low 7 bits as often as the next byte says, plus 1."""
    cells = []
    while len(cells) < count and at < len(data):
        v = data[at]
        at += 1
        if v & 0x80:
            cells.extend([v & 0x7F] * ((data[at] if at < len(data) else 0) + 1))
            at += 1
        else:
            cells.append(v)
    return cells[:count]


class LayoutError(ValueError):
    """The ROM's code doesn't give a sensible answer: the table can't be read."""


class MapLayouts:
    """The rooms' pictures, found by the ROM's own decoder. `short` lists the layouts whose stored length is less than
    a room: the game shows whatever its buffer held, so those cells are not the room's."""

    def __init__(self, data):
        self.rom = D.Rom(data, "lorom")
        self._spans, self._cells = {}, {}
        self.short = []

    def span(self, index, msb=0, under=0):
        """(file offset, length) of layout `index` as the field code loads it for a map with the layout bit `msb`
        (map property byte 10 bit 0) in world `under` ($1701)."""
        key = index, bool(msb), bool(under)
        if key not in self._spans:
            c = snes_cpu.Cpu(self.rom)
            c.a, c.ram[0x0FE5], c.ram[0x1701] = index, int(key[1]), int(key[2])
            try:
                c.run(ROOM_LAYOUT[0], stop={ROOM_LAYOUT[1]}, limit=2000)
            except snes_cpu.Stuck as e:
                raise LayoutError(f"room layout {index}: {e}") from None
            at = self.rom.offset(c.ram[0x06] << 16 | 0x8000 + c.ram_word(0x3D) & 0xFFFF)
            size = c.ram_word(0x40)
            if at is None or c.ram_word(0x3D) >= 0x8000:
                raise LayoutError(f"room layout {index}: its pointer {c.ram[0x06]:02X}:{c.ram_word(0x3D):04X} is not in the ROM")
            self._spans[key] = at, size
        return self._spans[key]

    def cells(self, index, msb=0, under=0):
        """32 rows of 32 cells."""
        key = index, bool(msb), bool(under)
        if key not in self._cells:
            at, size = self.span(*key)
            if len(unpack_cells(self.rom.data[at:at + size], 0)) < 1024:
                self.short.append(key)
            cells = unpack_cells(self.rom.data, at)
            if len(cells) < 1024:
                raise LayoutError(f"room layout {index}: runs off the ROM at {at:06X}")
            self._cells[key] = [cells[r * 32:(r + 1) * 32] for r in range(32)]
        return self._cells[key]
