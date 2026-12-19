"""Free chain: move a pre-linked module from one menu window to another.

Every chain slot of the pedal is a menu, and the loader copies a module's code to that menu's ITCM
window and its constants to that menu's SDRAM window. Factory modules are linked to absolute
addresses of their own window, so putting (say) a delay in the MOD slot means re-linking the binary
for the MOD window. Valeton does exactly that for the effects that appear in two menus (OD 9, the
boosts and Hammy are in PRE and in DST/WAH, same id, each linked for its own window).

The module carries no relocation table, so the references are recovered from the code:

    recursive-descent disassembly from Init / Process (plus every code pointer it finds), and
      movw/movt pairs        -> 32-bit value split over two instructions
      pc-relative literals   -> words in the code's literal pools
      bl / b.w out of module -> calls into the app (pc-relative: they move with the code)
      words of the constants -> tables copied to SDRAM
    a value that points into the module's own windows (code, OCRAM, SDRAM) is an address and is
    moved by that window's delta; everything else is left alone.

That is a heuristic, so nothing is trusted until verify() has run the original in its window and
the copy in the new one side by side in the emulator: bit-identical output over several signals and
knob settings, and no access to the old window, or the copy is refused.
"""
import struct

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_MCLASS
from capstone import arm_const as C

from .library import Entry, MENUS

_md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
_md.detail = True

REGIONS = ('code', 'iram', 'sram')
SPECIAL = {3, 6, 11}                  # NS ClONE / CAB IR engines get a data pointer in Init; VOL is the output


class RelocError(ValueError):
    pass


def _size(w, r):
    return {'code': w.code_cap, 'iram': w.iram_size, 'sram': w.sram_size}[r]


def _base(w, r):
    return {'code': w.code, 'iram': w.iram, 'sram': w.sram}[r]


def region_of(v, w):
    for r in REGIONS:
        n = _size(w, r)
        if n and _base(w, r) <= v < _base(w, r) + n:
            return r
    return None


# ---- Thumb-2 encodings ------------------------------------------------------------------------
def _hw(code, o):
    return struct.unpack_from('<HH', code, o)


def _imm16_get(h1, h2):
    return ((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11) | (((h2 >> 12) & 7) << 8) | (h2 & 0xFF)


def _imm16_put(h1, h2, v):
    h1 = (h1 & ~0x040F) | ((v >> 12) & 0xF) | (((v >> 11) & 1) << 10)
    h2 = (h2 & ~0x70FF) | (((v >> 8) & 7) << 12) | (v & 0xFF)
    return h1, h2


def _bl_put(h1, h2, disp):
    """B.W (T4) / BL (T1) / BLX (T2) with a new displacement (bytes from pc+4)"""
    if not -(1 << 24) <= disp < (1 << 24):
        raise RelocError('branch displacement %#x out of range' % disp)
    s = (disp >> 24) & 1
    i1, i2 = (disp >> 23) & 1, (disp >> 22) & 1
    j1, j2 = (1 - i1) ^ s, (1 - i2) ^ s
    imm10, imm11 = (disp >> 12) & 0x3FF, (disp >> 1) & 0x7FF
    h1 = 0xF000 | (s << 10) | imm10
    h2 = (h2 & 0xD000) | (j1 << 13) | (j2 << 11) | imm11
    return h1, h2


def _bcond_put(h1, h2, disp):
    """B<cond>.W (T3), +-1 MB"""
    if not -(1 << 20) <= disp < (1 << 20):
        raise RelocError('conditional branch displacement %#x out of range' % disp)
    s = (disp >> 20) & 1
    j2, j1 = (disp >> 19) & 1, (disp >> 18) & 1
    imm6, imm11 = (disp >> 12) & 0x3F, (disp >> 1) & 0x7FF
    h1 = (h1 & 0xFBC0) | (s << 10) | imm6
    h2 = (h2 & 0xD000) | (j1 << 13) | (j2 << 11) | imm11
    return h1, h2


# ---- analysis ---------------------------------------------------------------------------------
class Analysis:
    """refs: [(kind, offset, value, region)]  kind: 'movwt' (offset = (movw, movt)), 'lit', 'const'
    calls: [(offset, target, kind)] branches leaving the module; notes: things verify() should know"""

    def __init__(self):
        self.refs, self.calls, self.notes = [], [], []
        self.insns = {}                       # offset -> size
        self.pools = set()                    # literal-pool word offsets


def analyze(entry, w):
    code, lo = entry.code, w.code
    hi = lo + len(code)
    a = Analysis()
    roots = [entry.init & ~1, entry.process & ~1]
    seen_roots = set()

    def add_root(v):
        if v & 1 and lo <= (v & ~1) < hi and (v & ~1) not in seen_roots:
            roots.append(v & ~1)

    while roots:
        start = roots.pop()
        if start in seen_roots:
            continue
        seen_roots.add(start)
        pc = start
        recent = []                           # last few instructions, for tbb/tbh bounds
        in_it = 0                             # instructions left in an IT block (decoded one at a
                                              # time, capstone loses the IT state: 'bxeq lr' reads 'bx lr')
        while lo <= pc < hi and (pc - lo) not in a.insns:
            o = pc - lo
            if o in a.pools:
                a.notes.append('flow runs into a literal pool at %#x' % pc)
                break
            ins = next(_md.disasm(code[o:o + 4], pc, 1), None)
            if ins is None:
                a.notes.append('undecodable instruction at %#x' % pc)
                break
            a.insns[o] = ins.size
            m, ops = ins.mnemonic, ins.operands
            nxt = pc + ins.size
            ends = False
            for op in ops:                    # pc-relative literal loads
                if op.type == C.ARM_OP_MEM and op.mem.base == C.ARM_REG_PC and op.mem.index == 0:
                    t = ((pc + 4) & ~3) + op.mem.disp
                    if lo <= t <= hi - 4 and not m.startswith('tb'):
                        n = 8 if m in ('ldrd', 'vldr') and ins.op_str.startswith('d') else 4
                        for k in range(0, n, 4):
                            a.pools.add(t - lo + k)
            if m in ('bl', 'blx') and ops and ops[0].type == C.ARM_OP_IMM:
                t = ops[0].imm
                if lo <= t < hi:
                    roots.append(t)
                else:
                    a.calls.append((o, t, m))
            elif m in ('tbb', 'tbh'):
                n = None
                for p in reversed(recent):
                    if p.mnemonic.startswith('cmp') and p.operands[1].type == C.ARM_OP_IMM:
                        n = p.operands[1].imm + 1
                        break
                if n is None:
                    raise RelocError('%s at %#x: table size not found' % (m, pc))
                tsz = 1 if m == 'tbb' else 2
                tb = nxt
                for k in range(n):
                    e = code[tb - lo + k] if tsz == 1 else struct.unpack_from('<H', code, tb - lo + 2 * k)[0]
                    roots.append(tb + 2 * e)
                for k in range(0, (n * tsz + 1) & ~1, 2):
                    a.insns[tb - lo + k] = 2          # the table is data, never decoded as code
                ends = True
            elif m.startswith('b') and m not in ('bic', 'bics', 'bfi', 'bfc', 'bkpt') and ops and \
                    ops[0].type == C.ARM_OP_IMM:
                t = ops[0].imm
                cond = m not in ('b', 'b.w') or ins.cc not in (C.ARM_CC_AL, C.ARM_CC_INVALID)
                if lo <= t < hi:
                    roots.append(t)
                else:
                    a.calls.append((o, t, m))
                ends = not cond
            elif m in ('cbz', 'cbnz'):
                roots.append(ops[1].imm)
            elif m in ('bx', 'blx') and ops and ops[0].type == C.ARM_OP_REG:
                ends = m == 'bx'
            elif m.startswith('pop') or m.startswith('ldm'):
                ends = any(op.type == C.ARM_OP_REG and op.reg == C.ARM_REG_PC for op in ops)
            elif m.startswith('ldr') and ops and ops[0].type == C.ARM_OP_REG and ops[0].reg == C.ARM_REG_PC:
                ends = True
            elif m == 'udf' or m.startswith('mov') and ops and ops[0].type == C.ARM_OP_REG and \
                    ops[0].reg == C.ARM_REG_PC:
                ends = True
            conditional = in_it > 0
            in_it = len(m) - 1 if m.startswith('it') else max(0, in_it - 1)
            if ends and not conditional and ins.cc in (C.ARM_CC_AL, C.ARM_CC_INVALID):
                break
            recent = (recent + [ins])[-6:]
            pc = nxt

    # movw/movt pairs: armcc schedules them apart, often across branches, so they are paired in address
    # order over every decoded instruction (a movw is dropped when its register is written meanwhile)
    regs, orphans = {}, 0
    for o in sorted(a.insns):
        ins = next(_md.disasm(code[o:o + 4], lo + o, 1), None)
        if ins is None:
            continue
        m, ops = ins.mnemonic, ins.operands
        if m.startswith('movw') and len(ops) == 2 and ops[1].type == C.ARM_OP_IMM:
            regs[ops[0].reg] = (o, ops[1].imm & 0xFFFF)
        elif m.startswith('movt') and len(ops) == 2:
            if ops[0].reg not in regs:
                orphans += 1
                continue
            wo, low = regs.pop(ops[0].reg)
            v = ((ops[1].imm & 0xFFFF) << 16) | low
            r = region_of(v, w)
            if r:
                a.refs.append(('movwt', (wo, o), v, r))
                if v & 1 and r == 'code':
                    a.notes.append('code pointer %#x built with movw/movt' % v)
        else:
            for reg in ins.regs_access()[1]:
                regs.pop(reg, None)
    if orphans:
        a.notes.append('%d movt without a movw' % orphans)
    for o in sorted(a.pools):
        if o in a.insns:
            a.notes.append('literal at %#x overlaps code' % (lo + o))
            continue
        v = struct.unpack_from('<I', code, o)[0]
        r = region_of(v, w)
        if r:
            a.refs.append(('lit', o, v, r))
            add_root(v)
    # data the code keeps in its own window (tables, pointer tables): every aligned word that is not an
    # instruction or a pool literal and points into the module's windows
    cover = bytearray(len(code))
    for o, n in a.insns.items():
        cover[o:o + n] = b'\1' * n
    for o in a.pools:
        cover[o:o + 4] = b'\1' * 4
    for o in range(0, len(code) - 3, 4):
        if not any(cover[o:o + 4]):
            v = struct.unpack_from('<I', code, o)[0]
            r = region_of(v, w)
            if r:
                a.refs.append(('lit', o, v, r))
    for o in range(0, len(entry.const) - 3, 4):
        v = struct.unpack_from('<I', entry.const, o)[0]
        r = region_of(v, w)
        if r:
            a.refs.append(('const', o, v, r))
    if a.refs and any(k == 'const' and r == 'code' and v & 1 for k, o, v, r in a.refs):
        a.notes.append('code pointers in the constants (not followed)')
    return a


def needs(entry, w, a=None, measured=None):
    """bytes the module needs in each region of a window: code, constants + SDRAM state, OCRAM state"""
    a = a or analyze(entry, w)
    need = {'code': len(entry.code), 'iram': 0, 'sram': len(entry.const)}
    for kind, o, v, r in a.refs:              # code too: some modules keep state past their code, in ITCM
        need[r] = max(need[r], v - _base(w, r) + 4)
    if measured:
        need['iram'] = max(need['iram'], measured[0])
        need['sram'] = max(need['sram'], measured[1])
    return need


def _align(n, k):
    return (n + k - 1) & ~(k - 1)


class Plan:
    """where each part of the module goes in the destination window.
    segs: [(src_lo, src_hi, dst_lo)] address ranges; fold: constants appended to the code (ITCM).
    Memory only ever moves to faster memory (SDRAM -> OCRAM / ITCM), so the DSP cost cannot grow."""

    def __init__(self, segs, fold=False, layout=None):
        self.segs, self.fold, self.layout = segs, fold, layout or {}

    def map(self, v):
        for lo, hi, d in self.segs:
            if lo <= v < hi:
                return (v - lo + d) & 0xFFFFFFFF
        return None


def straight(entry, src, dst):
    """every region to the same region of `dst` (what a re-link by the toolchain would do)"""
    return Plan([(_base(src, r), _base(src, r) + _size(src, r), _base(dst, r)) for r in REGIONS if _size(src, r)],
                layout={'code': 'code', 'iram': 'iram', 'sram': 'sram'})


def plan(entry, src, dst, need):
    """a Plan for `dst`, or RelocError saying what does not fit"""
    nc, ni, ns = need['code'], need['iram'], need['sram']
    nconst = len(entry.const)
    if nc > dst.code_cap:
        raise RelocError('does not fit: code needs %d bytes, the %s window has %d' % (nc, MENUS[dst.menu], dst.code_cap))
    segs = [(src.code, src.code + src.code_cap, dst.code)]
    layout = {'code': 'code'}
    if ni:
        if ni > dst.iram_size:
            raise RelocError('does not fit: OCRAM needs %d bytes, the %s window has %d'
                             % (ni, MENUS[dst.menu], dst.iram_size))
        segs.append((src.iram, src.iram + src.iram_size, dst.iram))
        layout['iram'] = 'iram'
    if not ns:
        return Plan(segs, layout=layout)
    if ns <= dst.sram_size:
        segs.append((src.sram, src.sram + src.sram_size, dst.sram))
        layout['sram'] = 'sram'
        return Plan(segs, layout=layout)
    # no room in the destination's SDRAM: constants after the code, SDRAM state into spare OCRAM
    state = ns - nconst
    tail = _align(nc, 4)
    if tail + nconst > dst.code_cap:
        raise RelocError('does not fit: SDRAM needs %d bytes, the %s window has %d, and code + constants '
                         '(%d) do not fit its code window (%d)' % (ns, MENUS[dst.menu], dst.sram_size,
                                                                  tail + nconst, dst.code_cap))
    if state > 0:
        ob = _align(ni, 8)
        if ob + state > dst.iram_size:
            raise RelocError('does not fit: SDRAM needs %d bytes, the %s window has %d, and its %d bytes of '
                             'SDRAM state do not fit the spare OCRAM (%d)' % (
                                 ns, MENUS[dst.menu], dst.sram_size, state, dst.iram_size - ob))
        segs.append((src.sram, src.sram + nconst, dst.code + tail))
        segs.append((src.sram + nconst, src.sram + src.sram_size, dst.iram + ob))
        layout['sram'] = 'const -> code, state -> OCRAM'
    else:
        segs.append((src.sram, src.sram + src.sram_size, dst.code + tail))
        layout['sram'] = 'const -> code'
    return Plan(segs, fold=True, layout=layout)


def relocate(entry, src, dst, a=None, plan=None):
    """a new Entry, linked for window `dst` following `plan` (default: region to region)"""
    a = a or analyze(entry, src)
    pl = plan or straight(entry, src, dst)
    code, const = bytearray(entry.code), bytearray(entry.const)

    def mv(v):
        nv = pl.map(v)
        if nv is None:
            raise RelocError('reference %#x has no place in the %s window' % (v, MENUS[dst.menu]))
        return nv
    for kind, o, v, r in a.refs:
        nv = mv(v)
        if kind == 'movwt':
            wo, to = o
            h1, h2 = _hw(code, wo)
            struct.pack_into('<HH', code, wo, *_imm16_put(h1, h2, nv & 0xFFFF))
            h1, h2 = _hw(code, to)
            struct.pack_into('<HH', code, to, *_imm16_put(h1, h2, nv >> 16))
        elif kind == 'lit':
            struct.pack_into('<I', code, o, nv)
        else:
            struct.pack_into('<I', const, o, nv)
    for o, t, m in a.calls:                           # the app stays where it is; the code moves
        pc = dst.code + o + 4
        h1, h2 = _hw(code, o)
        if m == 'blx':
            disp = t - (pc & ~3)
        else:
            disp = t - pc
        if (h2 & 0xD000) == 0x8000:                   # B<cond>.W
            nh = _bcond_put(h1, h2, disp)
        elif m in ('bl', 'blx', 'b', 'b.w') and (h2 & 0x8000):
            nh = _bl_put(h1, h2, disp)
        else:
            raise RelocError('%s at code+%#x leaves the module with a short branch' % (m, o))
        struct.pack_into('<HH', code, o, *nh)
    if pl.fold:                                       # the loader copies the code to ITCM verbatim
        code += b'\0' * (_align(len(code), 4) - len(code)) + const
        const = b''
    srom = pl.map(entry.srom)
    e = Entry.build(id=entry.id, name=entry.name, category=entry.category, params=[
        type(p)(**p.as_dict()) for p in entry.params], code=bytes(code), const=bytes(const),
        init=mv(entry.init), process=mv(entry.process), cost=entry.cost,
        link_id=entry.link_id, srom=entry.srom if srom is None else srom)
    e.hid = entry.hid
    return e


# ---- verification -----------------------------------------------------------------------------
def _signals(n_blocks, block):
    import math
    import random
    rnd = random.Random(150)
    sig = {
        'sine': [0.5 * math.sin(2 * math.pi * 220 * i / 48000) for i in range(n_blocks * block)],
        'noise': [rnd.uniform(-0.7, 0.7) for _ in range(n_blocks * block)],
        'impulse': [1.0 if i % 4096 == 0 else 0.0 for i in range(n_blocks * block)],
    }
    return sig


def _settings(entry):
    yield {}
    yield {p.name: p.max for p in entry.params}
    yield {p.name: p.min for p in entry.params}
    yield {p.name: p.min + (p.max - p.min) * 0.37 for p in entry.params}


def verify(orig, src, new, dst, app, blocks=48, windows=None, setup=None):
    """runs both side by side; returns a list of problems (empty = identical and isolated).
    `windows` (every menu's): the copy must also stay out of the other slots' windows - a module that
    keeps state past its code would otherwise spill into the next slot's code on the pedal.
    `setup(module_emu)` runs on both before Init (the CAB engine gets its IR there)"""
    from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_CODE
    from . import emu
    probs = []
    stray = []
    mine = [(_base(dst, r), _base(dst, r) + _size(dst, r)) for r in REGIONS if _size(dst, r)]
    fenced = [(_base(x, r), _size(x, r), x.menu) for x in (windows or [src]) if x.menu != dst.menu
              for r in REGIONS if _size(x, r)]

    def guard(uc, access, addr, size, value, d):
        if not any(lo <= addr < hi for lo, hi in mine):
            stray.append((addr, d))

    def fetch(uc, addr, size, d):
        if src.code <= addr < src.code + len(orig.code) and not dst.code <= addr < dst.code + len(new.code):
            stray.append((addr, src.menu))
    sigs = _signals(blocks, emu.BLOCK)
    for s in _settings(orig):
        for name, x in sigs.items():
            ma = emu.ModuleEmu(orig, src, app, measure=False)
            mb = emu.ModuleEmu(new, dst, app, measure=False)
            for b0, n0, mn in fenced:         # hooks only on fenced windows: unicorn stays fast elsewhere
                mb.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, guard, mn, begin=b0, end=b0 + n0 - 1)
            mb.uc.hook_add(UC_HOOK_CODE, fetch, begin=src.code, end=src.code + len(orig.code))
            for m in (ma, mb):
                for k, v in s.items():
                    m.set(k, v)
                if setup:
                    setup(m)
            try:
                ma.init()
                mb.init()
                for b in range(blocks):
                    blk = struct.pack('<%df' % (2 * emu.BLOCK), *[v for v in x[b * emu.BLOCK:(b + 1) * emu.BLOCK]
                                                                  for _ in (0, 1)])
                    ra, rb = ma.process_raw(blk), mb.process_raw(blk)
                    if ra != rb:
                        probs.append('output differs (%s, block %d, knobs %s)' % (name, b, s or 'default'))
                        break
            except RuntimeError as ex:
                probs.append('%s (%s, knobs %s)' % (ex, name, s or 'default'))
            if stray:
                addr, mn = stray[0]
                probs.append('the copy touches the %s %s window at %#x' % (
                    'old' if mn == src.menu else "neighbouring", MENUS[mn], addr))
            if probs:
                return probs
    return probs


def move(entry, src, dst, app, measured=None, windows=None):
    """analyze + capacity check + relocate + verify -> (Entry, report). Raises RelocError."""
    if src.menu == dst.menu:
        raise RelocError('same window')
    a = analyze(entry, src)
    if measured is None:
        from . import emu
        r = emu.run(entry, src, app, blocks=32)
        measured = r['ram']
        r2 = emu.run(entry, src, app, blocks=32, settings={p.name: p.max for p in entry.params})
        measured = tuple(max(x, y) for x, y in zip(measured, r2['ram']))
    need = needs(entry, src, a, measured)
    pl = plan(entry, src, dst, need)
    e = relocate(entry, src, dst, a, pl)
    probs = verify(entry, src, e, dst, app, windows=windows)
    if probs:
        raise RelocError('verification failed: ' + '; '.join(probs[:3]))
    kinds = {}
    for k, *_ in a.refs:
        kinds[k] = kinds.get(k, 0) + 1
    return e, dict(need=need, refs=kinds, calls=len(a.calls), notes=a.notes[:5], layout=pl.layout)
