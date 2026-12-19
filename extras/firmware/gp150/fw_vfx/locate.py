"""Find in another model's app each address VFX (and its emulator) uses on the GP-150, and show the evidence.

    python -m fw_vfx.locate REF.bin OTHER.bin                  # the table, with the evidence of each address
    python -m fw_vfx.locate REF.bin OTHER.bin --show lib_init  # that address side by side
    python -m fw_vfx.locate REF.bin OTHER.bin --check          # compare with core/targets.py (exit 1 on a difference)

Nothing is assumed about the distance between the two apps. A **signature** is a run of instructions with what a rebuild
moves masked out (branch targets, the offsets of pc-relative loads); everything else, registers and immediates included,
must be equal. An address is found by every way that applies, and the ways must agree:

  body      its own signature, which must match exactly one place in the other app
  callers   each bl to it in the reference: the signature around that call, then the target of the matched call
  literals  each pc-relative load of its value (a RAM or table address): the signature around the load, then the word there
"""
import argparse
import re
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB

from core.project import GP150

ITCM_SEG, SDRAM_SEG = 0x00000000, 0x80000000
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)

# name -> (kind, GP-150 V1.1.1 address, what it is). kind: 'code' a function or a place in one; 'lit' a value loaded from literal pools
REFS = {
    # the VFX hook and what listext.c calls
    'lib_init':       ('code', 0x3f4c, 'library init: the hook'),
    'lib_init_call':  ('code', 0x26d9c, 'its caller at boot'),
    'l_ptr':          ('lit', 0x20258514, 'L = pointer to the library copy in RAM'),
    'nam_ptr':        ('code', 0xe4cc, 'NAM slot -> .vfx pointer'),
    'snap_ptr':       ('code', 0xeef4, 'SnapTone slot -> 4 KB block'),
    'nam_name':       ('code', 0xe85c, 'NAM slot -> name'),
    'midi_route':     ('code', 0x82fc, 'router of the 0x10xx commands'),
    'midi_table':     ('lit', 0x30ad0, 'its handler table'),
    'app_malloc':     ('code', 0x6ac, 'malloc'),
    'app_free':       ('code', 0x70a, 'free'),
    'app_reply':      ('code', 0x1adcc, 'send a reply'),
    'enter_update':   ('code', 0x1a248, 'shut the peripherals down and ask for a reset into the bootloader'),
    'delay_ms':       ('code', 0x2295c, 'task delay'),
    'periph_1d':      ('code', 0x2dbb0, 'shutdown sequence: peripheral message 0x1d'),
    'periph_on':      ('code', 0x2daf4, 'shutdown sequence: state read'),
    'periph_0d':      ('code', 0x2d964, 'shutdown sequence: peripheral message 0x0d'),
    'periph_0c':      ('code', 0x2d8f4, 'shutdown sequence: peripheral message 0x0c'),
    'periph_0e':      ('code', 0x2d92c, 'shutdown sequence: peripheral message 0x0e'),
    'restart_base':   ('lit', 0x2025cb34, 'RAM: the reset request is the u16 at +0x26'),
    'restart_buf':    ('lit', 0x2025a710, 'RAM: cleared by the shutdown sequence'),
    # what the version 5 commands call (0x1000 stores, 0x1003 reports the slots)
    'nam_store':      ('code', 0xea78, 'NAM slot store (slot, name, data, length)'),
    'snap_store':     ('code', 0xf55c, 'SnapTone slot store (slot, name, data, length)'),
    'nam_empty':      ('code', 0xe7f4, 'NAM slot -> 1 if empty'),
    'snap_empty':     ('code', 0xf104, 'SnapTone slot -> 1 if empty'),
    'snap_name':      ('code', 0xf16c, 'SnapTone slot -> name'),
    'state_lock':     ('code', 0x664, 'taken around the preset load flags'),
    'state_unlock':   ('code', 0x66c, 'and released'),
    # the readers of the lists and the preset load
    'lib_count':      ('code', 0x40ec, 'effects in a menu'),
    'lib_get':        ('code', 0x3f20, 'entry of (menu, index)'),
    'lib_load':       ('code', 0x410c, 'loader'),
    'lib_find':       ('code', 0x4084, 'index of an fxid'),
    'lib_set':        ('code', 0x997c, 'set the effect of a block (encoder 2)'),
    'preset_load':    ('code', 0xae80, 'preset load'),
    'preset_state':   ('lit', 0x2025bb34, 'the preset load flags'),
    'preset':         ('lit', 0x2025ab34, 'the active preset'),
    'loaded_hdr':     ('lit', 0x20266708, 'the loaded entry of each menu'),
    # the UI emulator (core/uiemu.py, core/uilive.py)
    'rt_entry':       ('code', 0x460, '__rt_entry'),
    'lcd_send':       ('code', 0x2fe40, 'send an LVGL area to the LCD'),
    'ticks':          ('lit', 0x202584e0, 'SysTick overflow counter'),
    'screen':         ('lit', 0x202584f4, 'current screen id'),
    'flash_read':     ('code', 0x10b5c, 'FlexSPI read'),
    'flash_erase':    ('code', 0x10978, 'FlexSPI erase'),
    'flash_program':  ('code', 0x10a98, 'FlexSPI program'),
    'boot_check':     ('code', 0x20e38, 'bootloader check'),
    'audio_wait':     ('code', 0x5d28, 'audio DMA handshake'),
    'key_scan':       ('code', 0x151d4, 'key state machine'),
    'ui_post':        ('code', 0x2a760, 'queue a UI event'),
    'lv_flush_wait':  ('code', 0x80030584, '_lv_disp_refr: wait while flushing'),
    'lv_tick_inc':    ('code', 0x8002f6e8, 'lv_tick_inc'),
    'lv_tick':        ('lit', 0x20258fe4, 'LVGL tick state (the milliseconds at +4)'),
}


class Image:
    def __init__(self, project):
        self.p = project
        self.segs = [(va, bytes(d)) for va, d in project.app.segments]
        self.code = [(va, d) for va, d in self.segs if va in (ITCM_SEG, SDRAM_SEG)]
        self._calls = self._lits = None

    def seg(self, a):
        for va, d in self.segs:
            if va <= a < va + len(d):
                return va, d
        raise KeyError('%#x is not in the app image' % a)

    def u32(self, a):
        return self.p.app.u32(a)

    def insns(self, a, n):
        """up to n instructions from a (stops at data capstone cannot read)"""
        va, d = self.seg(a)
        out = []
        for i in MD.disasm(d[a - va:a - va + 4 * n], a):
            out.append(i)
            if len(out) == n:
                break
        return out

    def calls(self):
        """{target: [call sites]} of every bl in the code segments (a halfword scan)"""
        if self._calls is None:
            self._calls = {}
            for va, d in self.code:
                for o in range(0, len(d) - 3, 2):
                    h1, h2 = struct.unpack_from('<HH', d, o)
                    if (h1 & 0xf800) == 0xf000 and (h2 & 0xd000) == 0xd000:
                        self._calls.setdefault(bl_target(va + o, h1, h2), []).append(va + o)
        return self._calls

    def lits(self):
        """{value: [addresses of pc-relative loads of it]}"""
        if self._lits is None:
            self._lits = {}
            for va, d in self.code:
                for o in range(0, len(d) - 3, 2):
                    t = lit_at(d, va, o)
                    if t is not None and 0 <= t - va <= len(d) - 4:
                        self._lits.setdefault(struct.unpack_from('<I', d, t - va)[0], []).append(va + o)
        return self._lits


def bl_target(a, h1, h2):
    s = (h1 >> 10) & 1
    i1, i2 = 1 ^ ((h2 >> 13) & 1) ^ s, 1 ^ ((h2 >> 11) & 1) ^ s
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
    return (a + 4 + imm - (s << 25)) & 0xffffffff


def lit_at(d, va, o):
    """the address of the word a pc-relative ldr at offset o loads, or None"""
    h1 = struct.unpack_from('<H', d, o)[0]
    pc = (va + o + 4) & ~3
    if (h1 & 0xf800) == 0x4800:
        return pc + (h1 & 0xff) * 4
    if (h1 & 0xff7f) == 0xf85f:
        imm = struct.unpack_from('<H', d, o + 2)[0] & 0xfff
        return pc + imm if h1 & 0x80 else pc - imm
    return None


def pattern(i):
    """the regex of one instruction, with what a rebuild moves left open"""
    b = bytes(i.bytes)
    h1 = b[0] | b[1] << 8
    any_ = lambda n: b'.' * n
    esc = re.escape
    if len(b) == 2:
        if (h1 & 0xf800) == 0x4800 or (h1 & 0xf800) == 0xa000:      # ldr/adr rd, [pc, #imm]
            return any_(1) + esc(b[1:2])
        if (h1 & 0xf800) == 0xe000:                                  # b
            return any_(1) + b'[\\xe0-\\xe7]'
        if (h1 & 0xf000) == 0xd000 and (h1 >> 8) & 0xf < 0xe:        # b<cc>
            return any_(1) + esc(b[1:2])
        if (h1 & 0xf500) == 0xb100:                                  # cbz / cbnz: keep op and register
            return b'.' + esc(b[1:2]) if not h1 & 0x200 else b'.' + b'[' + esc(bytes([b[1] & ~2])) + esc(bytes([b[1] | 2])) + b']'
        return esc(b)
    h2 = b[2] | b[3] << 8
    if (h1 & 0xf800) == 0xf000 and (h2 & 0x8000):                    # b.w / bl / b<cc>.w
        return any_(4)
    if (h1 & 0xff7f) == 0xf85f:                                      # ldr.w rt, [pc, #imm]
        return any_(2) + any_(1) + b'[' + b''.join(esc(bytes([(b[3] & 0xf0) | k])) for k in range(16)) + b']'
    return esc(b)


def matches(img, ins):
    """addresses in img's code where the signature of `ins` matches"""
    rx = re.compile(b'(?=' + b''.join(pattern(i) for i in ins) + b')', re.DOTALL)
    return [va + m.start() for va, d in img.code for m in rx.finditer(d) if m.start() % 2 == 0]


def body_match(ref, other, a, lo=4, hi=96):
    """-> (address, instructions needed) for the shortest signature from `a` with exactly one match, then extended
    as far as it still matches: (address, unique_at, matched) or (None, candidates, 0)"""
    ins = ref.insns(a, hi)
    cands = []
    for n in range(lo, len(ins) + 1, 2):
        cands = matches(other, ins[:n])
        if len(cands) <= 1:
            break
    if len(cands) != 1:
        return None, len(cands), 0
    got, best = cands[0], n
    for m in range(n, len(ins) + 1, 2):
        if got in matches(other, ins[:m]):
            best = m
        else:
            break
    return got, n, best


def site_match(ref, other, site, before=(10, 6, 3, 0, 16), n=(6, 10, 16, 24)):
    """the address in `other` of the reference instruction at `site`, from a unique signature around it; None if none is unique"""
    va, d = ref.seg(site)
    for back in before:
        # a start `back` halfwords before the site whose disassembly lands on the site
        for start in range(site - 2 * back, site + 1, 2):
            if start < va:
                continue
            ins = ref.insns(start, 48)
            idx = next((k for k, i in enumerate(ins) if i.address == site), None)
            if idx is None:
                continue
            for extra in n:
                if idx + extra > len(ins):
                    break
                c = matches(other, ins[:idx + extra])
                if len(c) == 1:
                    got = other.insns(c[0], idx + 1)
                    if len(got) > idx:
                        return got[idx].address
                if not c:
                    break
            break
    return None


def locate(ref, other, name, max_sites=24):
    """-> dict(name, ref, addr, votes {way: [agreeing, [the others]]}, detail)"""
    kind, a, what = REFS[name]
    out = dict(name=name, ref=a, what=what, kind=kind, votes={})
    found = {}
    if kind == 'code':
        got, need, length = body_match(ref, other, a)
        out['body'] = (got, need, length)
        if got is not None:
            found.setdefault(got, []).append('body')
        for site in ref.calls().get(a, [])[:max_sites]:
            s = site_match(ref, other, site)
            if s is None:
                continue
            va, d = other.seg(s)
            h1, h2 = struct.unpack_from('<HH', d, s - va)
            if (h1 & 0xf800) == 0xf000 and (h2 & 0xd000) == 0xd000:
                found.setdefault(bl_target(s, h1, h2), []).append('call %#x -> %#x' % (site, s))
        # a function pointer in a literal pool or a table (thumb bit set)
        for site in (ref.lits().get(a | 1, []) + ref.lits().get(a, []))[:max_sites]:
            s = site_match(ref, other, site)
            if s is not None:
                va, d = other.seg(s)
                v = struct.unpack_from('<I', d, lit_at(d, va, s - va) - va)[0]
                found.setdefault(v & ~1, []).append('pointer %#x -> %#x' % (site, s))
    else:
        for site in ref.lits().get(a, [])[:max_sites]:
            s = site_match(ref, other, site)
            if s is None:
                continue
            va, d = other.seg(s)
            t = lit_at(d, va, s - va)
            if t is not None:
                found.setdefault(struct.unpack_from('<I', d, t - va)[0], []).append('load %#x -> %#x' % (site, s))
    out['refs'] = len(ref.lits().get(a, [])) if kind == 'lit' else len(ref.calls().get(a, []))
    ranked = sorted(found.items(), key=lambda kv: -len(kv[1]))
    out['found'] = ranked
    out['addr'] = ranked[0][0] if ranked and (len(ranked) == 1 or len(ranked[0][1]) > len(ranked[1][1])) else None
    return out


def describe(r):
    if r['addr'] is None:
        return '%-14s %#010x -> NOT FOUND  (%s) %s' % (r['name'], r['ref'], r['what'], [(hex(a), len(w)) for a, w in r['found']])
    ways = r['found'][0][1]
    ev = []
    if r['kind'] == 'code':
        got, need, length = r.get('body', (None, 0, 0))
        ev.append('body: unique with %d instructions, %d match' % (need, length) if got == r['addr'] else
                  'body: no unique match (%s)' % (need if got is None else 'it says %#x' % got))
    n = sum(w != 'body' for w in ways)
    if n:
        ev.append('%d %s agree (e.g. %s)' % (n, 'loads' if r['kind'] == 'lit' else 'references', next(w for w in ways if w != 'body')))
    others = [(hex(a), len(w)) for a, w in r['found'][1:]]
    if others:
        ev.append('DISAGREE %s' % others)
    return '%-14s %#010x -> %#010x  %+#x  %s' % (r['name'], r['ref'], r['addr'], r['addr'] - r['ref'], '; '.join(ev))


def side_by_side(ref, other, a, b, n=40):
    left, right = ref.insns(a, n), other.insns(b, n)

    def text(img, i):
        va, d = img.seg(i.address)
        t = lit_at(d, va, i.address - va)
        s = '%08x %-9s %s %s' % (i.address, bytes(i.bytes).hex(), i.mnemonic, i.op_str)
        if t is not None and 0 <= t - va <= len(d) - 4:
            s += '  =%#x' % struct.unpack_from('<I', d, t - va)[0]
        return s
    out = []
    for k in range(max(len(left), len(right))):
        x = left[k] if k < len(left) else None
        y = right[k] if k < len(right) else None
        same = x and y and re.fullmatch(pattern(x), bytes(y.bytes), re.DOTALL)
        out.append('%-64s %s %s' % (text(ref, x) if x else '', ' ' if same else '|', text(other, y) if y else ''))
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('ref')
    ap.add_argument('other')
    ap.add_argument('--show', action='append', default=[], metavar='NAME', help='side by side (repeatable; "all" for every one)')
    ap.add_argument('-n', type=int, default=40, help='instructions shown side by side')
    ap.add_argument('--check', action='store_true', help='compare with core/targets.py')
    a = ap.parse_args()
    ref, other = Image(GP150.open(a.ref)), Image(GP150.open(a.other))
    show = list(REFS) if a.show == ['all'] else a.show
    bad = 0
    table = None
    if a.check:
        from core import targets
        table = targets.of(other.p.model)
    for name in (show or REFS):
        r = locate(ref, other, name)
        print(describe(r))
        if table is not None:
            want = getattr(table, name)
            if want != r['addr']:
                bad += 1
                print('    core/targets.py has %#x' % want)
        if show and r['addr'] is not None:
            x, y = r['ref'], r['addr']
            if r['kind'] == 'lit':                               # show the first load that led to it
                m = re.match(r'load (\w+) -> (\w+)', r['found'][0][1][0])
                x, y = int(m[1], 16) - 8, int(m[2], 16) - 8
            print(side_by_side(ref, other, x, y, a.n))
            print()
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
