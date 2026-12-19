"""The GP-150 application (section b) as the chip sees it after boot, and the facts the effect
library depends on: the per-menu memory windows and the library loader's limits.

Section b starts with a load table (gp150-htfw FINDINGS §32):
    +0x10 (flash, size, 0x00000000)  -> ITCM image
    +0x1C (flash, size, 0x80000000)  -> SDRAM image
The SDRAM image begins with Keil's __main; its scatter-load table copies / decompresses (armlink
LZ77) / zeroes the RW regions. The per-menu window table lives in the decompressed OCRAM data.

Loader facts (ITCM, V1.1.1):
    0x3f4c  library init: lib[4] == 0x18 + 4*ncat, lib[0] == byte sum of lib[4:lib[4]],
            total size < buffer (0x200000), copies the whole library to RAM, ncat clamped to 12
    0x410c  load effect: magic at +0x24, code_size <= window code_cap, copies
            [code_off, +code_size) -> window code address (ITCM) and the rest of the entry -> window
            SDRAM address, then writes 0xFFAA0000 | index at +0
    0x4084  find effect index by the id at meta+0
    0x4378 / 0x4398  Init / Process trampolines (same ABI as the Matribox II Pro)
    0x8cd4.. sum of meta+0x10 (DSP cost) over the 12 slots, refused above 100 (CAB counts double in stereo)
    0x1e700 audio loop: 64 frames per block, slots run in the preset's routing order
"""
import struct

ITCM, SDRAM = 0x00000000, 0x80000000
H_COPY, H_DECOMP, H_ZERO = 0x800000A0, 0x8000003C, 0x800000BC
LIB_RAM_BUFFER = 0x200000            # mov.w r1, #0x200000 before bl 0x3f4c (V1.1.1)
NMENUS = 12


def armlink_decompress(src, so, n):
    """armlink __decompress (LZ77 variant), same handler as the Matribox II Pro's"""
    out = bytearray()
    i = so
    r3 = src[i]; i += 1
    while True:
        r4 = r3 & 3
        if r4 == 0:
            r4 = src[i]; i += 1
        r5 = r3 >> 4
        if r5 == 0:
            r5 = src[i]; i += 1
        for _ in range(r4 - 1):
            out.append(src[i]); i += 1
        if r5:
            back = src[i]; i += 1
            if (r3 & 0xC) == 0xC:
                back += src[i] << 8; i += 1
            else:
                back += (r3 & 0xC) << 6
            p = len(out) - back
            for _ in range(r5 + 2):
                out.append(out[p]); p += 1
        if len(out) >= n:
            break
        r3 = src[i]; i += 1
    return bytes(out[:n])


class App:
    """segments: [(address, bytes)], zero: [(address, size)], regions: the scatter-load table"""

    def __init__(self, section_b, flash_base=0x38000):
        b = section_b
        f0, s0, d0, f1, s1, d1 = struct.unpack_from('<6I', b, 0x10)
        if (d0, d1) != (ITCM, SDRAM):
            raise ValueError('unexpected load table in section b')
        self.version = b[8:12].decode('latin1')
        itcm = b[f0 - flash_base:f0 - flash_base + s0]
        sd = b[f1 - flash_base:f1 - flash_base + s1]
        adr = sd[8]                                   # __main: adr to the (start, end) offset pair
        tp = ((8 + 4) & ~3) + adr * 4
        a, e = struct.unpack_from('<ii', sd, tp)
        self.segments = [(ITCM, itcm), (SDRAM, sd)]
        self.zero, self.regions = [], []
        sdram_end = len(sd)
        for p in range(tp + a, tp + e, 16):
            load, exe, size, h = struct.unpack_from('<4I', sd, p)
            self.regions.append((load, exe, size, h))
            lo = load - SDRAM
            if h == H_COPY:
                self.segments.append((exe, sd[lo:lo + size]))
            elif h == H_DECOMP:
                self.segments.append((exe, armlink_decompress(sd, lo, size)))
            elif h == H_ZERO:
                self.zero.append((exe, size))
            if h in (H_COPY, H_DECOMP) and 0 < lo < sdram_end:
                sdram_end = lo                        # init data marks the end of the SDRAM code image
        self.segments[1] = (SDRAM, sd[:sdram_end])

    def read(self, addr, n):
        for va, d in self.segments:
            if va <= addr and addr + n <= va + len(d):
                return d[addr - va:addr - va + n]
        raise KeyError('address %#x not in the app image' % addr)

    def u32(self, addr):
        return struct.unpack('<I', self.read(addr, 4))[0]

    def find_windows(self, library):
        """Locate the 12-entry window table: 24-byte records (code, code_cap, iram, iram_size, sram,
        sram_size) in OCRAM data, the one whose code windows hold the entry points of every module
        the library has in that menu. Read from the firmware, never assumed, so another version works."""
        for va, d in self.segments:
            if not (0x20000000 <= va < 0x20300000):
                continue
            for o in range(0, len(d) - 24 * NMENUS + 1, 4):
                recs = [struct.unpack_from('<6I', d, o + 24 * k) for k in range(NMENUS)]
                if any(not (0x1000 <= r[0] < 0x80000) or not (0 < r[1] <= 0x40000) for r in recs):
                    continue
                if all(library.fits_window(k, recs[k][0], recs[k][1]) for k in range(NMENUS)):
                    return va + o, [Window(k, *r) for k, r in enumerate(recs)]
        raise LookupError('menu window table not found')


class Window:
    __slots__ = ('menu', 'code', 'code_cap', 'iram', 'iram_size', 'sram', 'sram_size')

    def __init__(self, menu, code, code_cap, iram, iram_size, sram, sram_size):
        self.menu, self.code, self.code_cap = menu, code, code_cap
        self.iram, self.iram_size, self.sram, self.sram_size = iram, iram_size, sram, sram_size

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):
        return ('<window %d code=%#x+%#x iram=%#x+%#x sram=%#x+%#x>' %
                (self.menu, self.code, self.code_cap, self.iram, self.iram_size, self.sram, self.sram_size))
