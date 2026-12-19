"""VFX: effects installed in slots as real entries of the effect lists (docs/vfx.md; the routine is listext.c).

An effect is the library entry sdk.build makes of a manifest for the firmware (code linked at the block's window, knobs, name, fxid), in
a VFX version 5 container (vfx-guitar-plugin-spec, spec/06-container.md) at the start of a slot: VFX slots 1..20 are the NAM slots and
21..70 the user SnapTone slots. At boot the hook on lib_init copies every such entry to free SDRAM and gives each block a table of its
own: the factory entries, then the installed ones by fxid. The same manifest builds the effect into the firmware or into a .vfx, with
the same fxid, so a preset works with either.

    python -m fw_vfx.listext G.json -o g.vfx [--fw FW.bin]          # the .vfx of a manifest (its "menu" is the block)
    python -m core apply FW.bin fw_vfx/examples/vfx-slots.json -o X.bin   # the image with the hook
    (on the pedal: the specification's tools/upload.py --port GP-150 --open 0x1070)

The app addresses (the hook, the functions the routine calls, its RAM) are per model, in core/targets.py. The ones in the comments are
the GP-150's.
"""
import base64
import json
import os
import struct
import subprocess
import tempfile
import zlib

from core import library, sdk, targets
from fw_vfx import namslots
try:
    from fw_free_chain import chain                  # also registers it: this build reads chain images
except ImportError:                                  # optional: a deployment may leave the package out (the Docker image does)
    chain = None

HERE = os.path.dirname(os.path.abspath(__file__))
MAGIC = 0x4C584656                               # 'VFXL': first word of the blob in section b
ALIGN = 0x100
CMD_WRITE = 0x1000                               # set: [u16 slot][u16 0][container] (listext.c vfx_midi; spec/08-transport.md)
CMD_ENTRY = 0x1001                               # query: [u8 block][u8 0][u16 index] -> the effect in the common layout
CMD_INFO = 0x1003                                # query: the pedal and its slots
CMD_RESTART = 0x1002                             # set (P = 0): RESTART_KEY -> reply [status u16], then the pedal restarts
RESTART_KEY = b'VFXR'
VFX_MAGIC = b'VFX\0'
VFX_VERSION = 5
HEADER = struct.Struct('<4sHHII16sHBBI24s')      # spec/06-container.md
TARGET, ABI = b'gp150', 1
BLOCK_NAMES = ('gate', 'pre', 'wah', 'drive', 'amp', 'eq', 'mod', 'delay', 'reverb')
BLOCK_MENU = (5, 0, 1, 2, 4, 7, 8, 9, 10)        # the menu of each (listext.c BLOCK_MENU)
BLOCK_OF = {m: i for i, m in enumerate(BLOCK_MENU)}
MENU_NAMES = {0: 'PRE', 1: 'WAH', 2: 'DST', 4: 'AMP', 5: 'NR', 7: 'EQ', 8: 'MOD', 9: 'DLY', 10: 'RVB'}
NAM_ROOM, SNAP_ROOM = 7980, 4096                 # the largest container of a NAM slot and of a SnapTone one
N_SNAP = 50                                      # the user SnapTone slots, after the NAM ones
PART_MAGIC, PART_VERSION = b'VFXP', 1            # a part of a container larger than a slot (spec/06-container.md "Parts")
PART_EXTRA = struct.Struct('<BBHIII')            # after the 64 bytes of HEADER: index, count, 0, size and crc of the whole, 0
PART_HEADER = 80
MAX_PARTS, MAX_CONTAINER = 8, 32000
UNIT_OF = {163: 'percent', 30: 'percent', 39: 'db', 57: 'db', 25: 'ms', 63: 'ms', 115: 'ms', 34: 'hz', 35: 'hz', 106: 'hz', 22: 'hz',
           23: 'hz', 183: 's'}                   # display code (f3) -> unit (listext.c unit_of)
BLOCKS = (0, 1, 2, 4, 5, 7, 8, 9, 10)             # PRE WAH DST AMP NR EQ MOD DLY RVB

RAM_ROOM = 0x4000                                # the code that runs from RAM, at the start of the SDRAM area (listext.c VFX_RAM_ROOM)
LINKER = '''
SECTIONS {
  . = %#x;
  .boot : { *(.boot*) . = ALIGN(4); }
  .ramcode %#x : AT(ADDR(.boot) + SIZEOF(.boot)) { __ram_start = .; KEEP(*(.ramhead)) *(.text*) *(.rodata*) . = ALIGN(4); __ram_end = .; }
  __ram_load = LOADADDR(.ramcode);
  .data : { *(.data*) }
  .bss : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
'''


def defines(t):
    """the -D flags of listext.c for a model"""
    v = dict(L_PTR=t.l_ptr, LIB_RESUME=t.lib_resume, NAM_PTR=t.nam_ptr, SNAP_PTR=t.snap_ptr, NAM_RESUME=t.nam_resume, SNAP_RESUME=t.snap_resume,
             LIB_SET=t.lib_set, LIB_SET_RESUME=t.lib_set_resume, PRESET=t.preset,
             AREA=t.area, AREA_END=t.area_end,
             APP_MALLOC=t.app_malloc, APP_FREE=t.app_free, APP_REPLY=t.app_reply,
             DELAY_MS=t.delay_ms, PERIPH_1D=t.periph_1d, PERIPH_ON=t.periph_on, PERIPH_0D=t.periph_0d,
             PERIPH_0C=t.periph_0c, PERIPH_0E=t.periph_0e, RESTART_BASE=t.restart_base, RESTART_OFF=targets.RESTART_OFF,
             RESTART_BUF=t.restart_buf, RESTART_BUF_SIZE=targets.RESTART_BUF_SIZE, NAM_STORE=t.nam_store, SNAP_STORE=t.snap_store,
             NAM_EMPTY=t.nam_empty, SNAP_EMPTY=t.snap_empty, NAM_NAME=t.nam_name, SNAP_NAME=t.snap_name, STATE_LOCK=t.state_lock,
             STATE_UNLOCK=t.state_unlock, PRESET_STATE=t.preset_state)
    return ['-DVFX_%s=%#xu' % kv if kv[0] not in ('L_PTR', 'LIB_RESUME', 'NAM_RESUME', 'SNAP_RESUME', 'LIB_SET_RESUME', 'PRESET') else '-DVFX_%s=%#x' % kv for kv in v.items()]


def compile_hook(org, outdir, t, windows, n_nam=namslots.SLOTS_FACTORY):
    """listext.c for the model `t` (core/targets.py) linked at `org` (XIP) -> (code, addresses of vfx_lib_init, the MIDI stub and the two guard
    stubs, and the symbols of the code that runs from RAM)"""
    zig = sdk.find_zig()
    at = {w.menu: w.code for w in windows}
    table = '-DVFX_WINDOWS=%s' % ','.join('%#xu' % (at.get(m, 0) if m in BLOCKS else 0) for m in range(12))
    flags = [f for f in sdk.CFLAGS if f != '-O2'] + ['-Os', '-I', sdk.SDK, table, '-DVFX_N_NAM=%d' % n_nam] + defines(t)
    obj = os.path.join(outdir, 'listext.o')
    r = subprocess.run([zig, 'cc'] + flags + ['-c', os.path.join(HERE, 'listext.c'), '-o', obj], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('listext.c: compile failed\n' + r.stderr)
    ld = os.path.join(outdir, 'listext.ld')
    with open(ld, 'w') as f:
        f.write(LINKER % (org, t.area))
    elf = os.path.join(outdir, 'listext.elf')
    r = subprocess.run([zig, 'ld.lld', '-T', ld, '--gc-sections', '--undefined=vfx_boot', '--undefined=vfx_midi_stub', '--undefined=vfx_nam_stub', '--undefined=vfx_snap_stub',
                        '--undefined=vfx_nam_guard', '--undefined=vfx_snap_guard', '--undefined=vfx_set_stub', '--undefined=vfx_set_guard', '-o', elf, obj], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('listext.c: link failed\n' + r.stderr)
    secs, syms = sdk.read_elf(elf)
    for n in ('.data', '.bss'):
        if secs.get(n, {}).get('size'):
            raise ValueError('listext.c has %d bytes of %s: it runs from the flash and has no RAM' % (secs[n]['size'], n))
    boot, ram = secs.get('.boot'), secs.get('.ramcode')
    if not boot or not ram or boot['addr'] != org or ram['addr'] != t.area or any(n not in syms for n in ('vfx_boot', 'vfx_midi_stub', 'vfx_nam_stub', 'vfx_snap_stub', 'vfx_nam_guard', 'vfx_snap_guard', 'vfx_set_stub', 'vfx_set_guard')):
        raise ValueError('listext.c: .boot not at %#x or .ramcode not at %#x' % (org, t.area))
    if secs.get('.text', {}).get('size') or secs.get('.rodata', {}).get('size'):
        raise ValueError('listext.c: code or constants left out of the linker script')
    if len(ram['data']) > RAM_ROOM:
        raise ValueError('listext.c: %d bytes run from RAM, room for %d' % (len(ram['data']), RAM_ROOM))
    code = boot['data'] + ram['data']                    # the copy follows the boot code in the flash (__ram_load)
    return code, syms['vfx_boot'] | 1, syms['vfx_midi_stub'] | 1, (syms['vfx_nam_stub'] | 1, syms['vfx_snap_stub'] | 1, syms['vfx_set_stub'] | 1), syms


def find_blob(b, start):
    at = (start + ALIGN - 1) & ~(ALIGN - 1)
    if len(b) >= at + 8 and struct.unpack_from('<I', b, at)[0] == MAGIC:
        return at, struct.unpack_from('<I', b, at + 4)[0]
    return None


def blob_start(project, b):
    """where the blob goes in section b: after the runs and the chain hook (if there)"""
    sec = project.fw.section('b')
    f0, s0, d0, f1, s1, _ = struct.unpack_from('<6I', b, 0x10)
    end = max(f0 + s0, f1 + s1) - sec.flash
    got = chain.find_hook(b, end) if chain else None
    return got[0] + got[1] if got else end


def check_app(project, b, itcm_off, t, installed):
    """refuses (ValueError) an app whose bytes are not the ones the addresses of `t` were mapped on"""
    def at(a, n):
        return bytes(b[itcm_off + a:itcm_off + a + n])
    site = at(t.lib_init, len(t.hook_orig))
    if site != t.hook_orig and not (installed and site[:4] == bytes.fromhex('dff800f0')):
        raise ValueError('lib_init (%#x) is not what %s %s has; vfx-slots was not installed' % (t.lib_init, t.model, t.version))
    for name, orig in t.guards:
        a = getattr(t, name)
        if installed and name in ('nam_ptr', 'snap_ptr', 'lib_set') and at(a, 4) == bytes.fromhex('dff800f0'):
            continue                                                  # the guard's jump (install): the 8 bytes it replaced are in listext.c
        if at(a, len(orig)) != orig:
            raise ValueError('%s (%#x) is not what %s %s has; vfx-slots was not installed' % (name, a, t.model, t.version))
    # the literals that name RAM: lib_init's L (the hook leaves its literal pool alone) and the router's table
    for what, ins, want in (('L of lib_init', t.lib_init + 4, t.l_ptr), ('the table of the 0x10xx router', t.midi_route + 0xE, t.midi_table)):
        if installed and ins < t.lib_init + 8:
            lit = t.lib_init + 0x118                               # the hook replaced the load; its literal is still there
        else:
            h1, h2 = struct.unpack_from('<HH', b, itcm_off + ins)
            lit = ((ins + 4) & ~3) + ((h1 & 0xff) * 4 if h1 & 0xf800 == 0x4800 else h2 & 0xfff)
        got = struct.unpack_from('<I', b, itcm_off + lit)[0]
        if got != want:
            raise ValueError('%s is %#x, %s %s has %#x; vfx-slots was not installed' % (what, got, t.model, t.version, want))
    check_shutdown(b, itcm_off, t)
    # the one call of lib_init, at boot
    h1, h2 = struct.unpack_from('<HH', b, itcm_off + t.lib_init_call)
    if (h1 & 0xf800) != 0xf000 or (h2 & 0xd000) != 0xd000 or bl_target(t.lib_init_call, h1, h2) != t.lib_init:
        raise ValueError('the boot does not call lib_init at %#x; vfx-slots was not installed' % t.lib_init_call)


# the app's shutdown before a reset (enter_update), which listext.c copies: its instructions outside the calls, and the calls by offset
SHUTDOWN_CODE = ((0x00, '70b51b4c45f65a209fed1a0ae084002084ed000a'), (0x18, '3220'), (0x1e, '002084f822003220'), (0x2a, '0025'),
                 (0x30, '40b10020'), (0x38, '3220'), (0x3e, '0020'), (0x44, '84f8235084f82450'), (0x50, '094840f22441'),
                 (0x5a, '07484ff0ff318170c1703220bde87040'))
SHUTDOWN_CALLS = ((0x14, 'periph_1d'), (0x1a, 'delay_ms'), (0x26, 'delay_ms'), (0x2c, 'periph_on'), (0x34, 'periph_0d'),
                  (0x3a, 'delay_ms'), (0x40, 'periph_0c'), (0x4c, 'periph_0e'), (0x6a, 'delay_ms'))


def check_shutdown(b, itcm_off, t):
    """refuses (ValueError) an app whose shutdown sequence is not the one listext.c copies, with the addresses of `t`"""
    a = t.enter_update
    bad = [off for off, code in SHUTDOWN_CODE if bytes(b[itcm_off + a + off:itcm_off + a + off + len(code) // 2]) != bytes.fromhex(code)]
    for off, name in SHUTDOWN_CALLS:
        h1, h2 = struct.unpack_from('<HH', b, itcm_off + a + off)
        if (h1 & 0xf800) != 0xf000 or (h2 & 0x9000) != 0x9000 or bl_target(a + off, h1, h2) != getattr(t, name):
            bad.append(off)
    # its literals: the two RAM addresses (ldr at +2, +0x50 and +0x5a) and the float it stores, 0.0 (vldr at +8)
    for off, want in ((0x02, t.restart_base), (0x50, t.restart_buf), (0x5a, t.restart_buf), (0x08, 0)):
        h1, h2 = struct.unpack_from('<HH', b, itcm_off + a + off)
        lit = ((a + off + 4) & ~3) + ((h2 if off == 0x08 else h1) & 0xff) * 4
        if struct.unpack_from('<I', b, itcm_off + lit)[0] != want:
            bad.append(off)
    if bad:
        raise ValueError('the shutdown sequence (%#x, offsets %s) is not what %s %s has; vfx-slots was not installed' % (
            a, ', '.join('%#x' % o for o in sorted(bad)), t.model, t.version))


def bl_target(a, h1, h2):
    s = (h1 >> 10) & 1
    i1, i2 = 1 ^ ((h2 >> 13) & 1) ^ s, 1 ^ ((h2 >> 11) & 1) ^ s
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
    return a + 4 + imm - (s << 25)


def install(project, b):
    """section b (bytes) with the hook blob appended and lib_init jumping to it"""
    t = targets.for_project(project)
    sec = project.fw.section('b')
    b = bytearray(b)
    f0 = struct.unpack_from('<I', b, 0x10)[0]
    itcm_off = f0 - sec.flash
    start = blob_start(project, b)
    have = find_blob(b, start)
    if have is None and any(b[start:]):
        raise ValueError('section b already has code after its runs (a C screen?); apply vfx-slots before the screens')
    check_app(project, b, itcm_off, t, have is not None)
    slot = struct.unpack_from('<I', b, itcm_off + t.midi_table)[0]
    if slot != 0 and not (have and 0 <= slot - (0x60000000 + sec.flash + have[0]) < have[1]):
        raise ValueError('the 0x100x entry of the MIDI table (%#x) is not empty: %#x' % (t.midi_table, slot))
    at = (start + ALIGN - 1) & ~(ALIGN - 1)
    org = 0x60000000 + sec.flash + at + 8
    with tempfile.TemporaryDirectory() as tmp:
        code, entry, midi, (nam_stub, snap_stub, set_stub), _ = compile_hook(org, tmp, t, project.windows, namslots.count(project, b))
    blob = struct.pack('<II', MAGIC, 8 + len(code)) + code
    if at + len(blob) > project.fw.flash_limit('b'):
        raise ValueError('the vfx-slots blob is %d bytes, section b has room for %d' % (len(blob), project.fw.flash_limit('b') - at))
    b = b[:start] + bytes(at - start) + blob
    if t.lib_init % 4:
        raise ValueError('lib_init (%#x) is not word aligned: the literal of the jump would be misplaced' % t.lib_init)
    b[itcm_off + t.lib_init:itcm_off + t.lib_init + 8] = struct.pack('<HHI', 0xF8DF, 0xF000, entry)      # ldr.w pc,[pc,#0] / .word vfx_lib_init
    struct.pack_into('<I', b, itcm_off + t.midi_table, midi)                                    # commands 0x100x -> vfx_midi
    for fn, stub in ((t.nam_ptr, nam_stub), (t.snap_ptr, snap_stub), (t.lib_set, set_stub)):    # the NS capture guards (listext.c)
        if fn % 4:
            raise ValueError('%#x is not word aligned: the literal of the jump would be misplaced' % fn)
        b[itcm_off + fn:itcm_off + fn + 8] = struct.pack('<HHI', 0xF8DF, 0xF000, stub)
    return bytes(b), dict(org=org, size=len(code), entry=entry, midi=midi, nam_stub=nam_stub, snap_stub=snap_stub, set_stub=set_stub)


def ram_symbols(project, b):
    """the symbols (addresses) of the blob installed in section b `b`: nam_orig / snap_orig (the app's functions without the guard), the guards"""
    t = targets.for_project(project)
    at, _ = find_blob(b, blob_start(project, b))
    with tempfile.TemporaryDirectory() as tmp:
        return compile_hook(0x60000000 + project.fw.section('b').flash + at + 8, tmp, t, project.windows, namslots.count(project, b))[4]


def container(entry_bytes, menu, name=None):
    """the version 5 container (what a pedal receives and stores) of a whole library entry for `menu`"""
    if menu not in BLOCK_OF:
        raise ValueError('menu %d takes no effects' % menu)
    if len(entry_bytes) % 4 or len(entry_bytes) < 0x60:
        raise ValueError('an entry is a multiple of 4 bytes, at least 96')
    fxid, name_off = struct.unpack_from('<II', entry_bytes, 0x34)
    if name is None:
        name = entry_bytes[name_off:entry_bytes.index(b'\0', name_off)].decode('latin1').rstrip()
    if not (0 < len(name) <= 23 and all(' ' <= c <= '~' for c in name)):
        raise ValueError('the name %r: 1..23 ASCII characters' % name)
    total = HEADER.size + len(entry_bytes)
    fields = [VFX_MAGIC, VFX_VERSION, HEADER.size, total, 0, TARGET, ABI, BLOCK_OF[menu], 0, fxid, name.encode()]
    fields[4] = zlib.crc32(HEADER.pack(*fields) + entry_bytes) & 0xFFFFFFFF
    out = HEADER.pack(*fields) + entry_bytes
    if total > MAX_CONTAINER:
        raise ValueError('the effect is %d bytes, the pedal takes %d' % (total, MAX_CONTAINER))
    return out


def read(data):
    """a container -> (menu, entry bytes), checked as the pedal's loader checks it"""
    if len(data) < HEADER.size:
        raise ValueError('not a VFX container')
    magic, version, header, total, crc, target, abi, block, flags, fxid, _ = HEADER.unpack_from(data)
    if magic != VFX_MAGIC or version != VFX_VERSION:
        raise ValueError('not a VFX container of version %d' % VFX_VERSION)
    if header < HEADER.size or header % 4 or header > total or total != len(data) or total % 4 or total > MAX_CONTAINER:
        raise ValueError('the sizes of the container do not hold')
    if zlib.crc32(data[:12] + bytes(4) + data[16:]) & 0xFFFFFFFF != crc:
        raise ValueError('the container does not match its crc')
    if target.rstrip(b'\0') != TARGET or abi != ABI:
        raise ValueError('made for another target (%r, ABI %d)' % (target.rstrip(b'\0'), abi))
    if block >= len(BLOCK_NAMES) or flags:
        raise ValueError('unknown block or flags')
    e = data[header:]
    if len(e) < 0x60 or struct.unpack_from('<I', e, 0x34)[0] != fxid:
        raise ValueError('the record does not match the header')
    return BLOCK_MENU[block], e


def vfx_file(data, description=None, options=None):
    """a container -> the .vfx document (JSON, one build) of spec/05-effect-file.md: the manifest comes from the record"""
    menu, raw = read(data)
    e = library.Entry(raw)
    name = HEADER.unpack_from(data)[10].split(b'\0')[0].decode('latin1')
    params, build_params = [], {}
    names = [p.name.rstrip() for p in e.params]
    for i, p in enumerate(e.params):
        q = {'name': names[i], 'min': _num(p.min), 'max': _num(p.max), 'step': _num(p.step), 'default': _num(p.default)}
        if p.idx != i:
            q['idx'] = p.idx
        if UNIT_OF.get(p.f3):
            q['unit'] = UNIT_OF[p.f3]
        if p.f3 == 0:
            q['switch'] = True
        o = (options or {}).get(p.idx)                  # the labels of a select knob: the record does not keep them
        if o and len(o) == int(p.max - p.min) + 1:
            q['options'] = list(o)
            q.pop('unit', None)
        if p.f2 & 0xF0 == 0x10 and p.f2 & 0x0F < len(names) and e.params[p.f2 & 0x0F].f3 == 0 and p.f2 & 0x0F != i:
            q['sync'] = names[p.f2 & 0x0F]
        params.append(q)
        build_params[names[i]] = {'f1': p.f1, 'f2': p.f2, 'f3': p.f3}
    doc = {'format': 'vfx', 'version': 1, 'name': name, 'block': BLOCK_NAMES[BLOCK_OF[menu]], 'id': '0x%08X' % e.id}
    if e.category:
        doc['category'] = e.category
    if description:
        doc['description'] = description
    doc['params'] = params
    build = {'target': TARGET.decode(), 'abi': ABI, 'menu': MENU_NAMES[menu], 'cost': e.cost, 'params': build_params,
             'binary': {'encoding': 'base64', 'data': base64.b64encode(data).decode()}}
    doc['builds'] = [build]
    return doc


def _num(v):
    v = float('%.7g' % v)
    return int(v) if v.is_integer() else v


def parse_entry_reply(args):
    """the arguments of a 0x1001 reply (the layout of spec/08-transport.md) -> {'menu', 'guest', 'index', 'count'} and, with an effect,
    {'id', 'name', 'category', 'cost', 'params': [{'name', 'min', 'max', 'step', 'default', 'idx', 'unit', 'flags', 'sync'}]}"""
    block, flags, index, count, _ = struct.unpack_from('<BBHHH', args)
    out = dict(menu=BLOCK_MENU[block], guest=bool(flags & 1), index=index, count=count)
    at = 8
    if len(args) <= at:
        return out

    def take(fmt):
        nonlocal at
        v = struct.unpack_from(fmt, args, at)
        at += struct.calcsize(fmt)
        return v

    def text():
        nonlocal at
        end = args.index(b'\0', at)
        s, at = args[at:end].decode('latin1'), end + 1
        return s
    fxid, _, cost, knobs, _ = take('<IBBBB')
    out.update(id=fxid, name=text(), category=text(), cost=cost, params=[])
    for _i in range(knobs):
        name = text()
        low, high, step, default, idx, unit, f, sync = take('<4f4B')
        suffix = text()
        options = [text() for _o in range(take('<B')[0])]
        out['params'].append(dict(name=name, min=_num(low), max=_num(high), step=_num(step), default=_num(default), idx=idx,
                                  unit=unit, flags=f, sync=sync, suffix=suffix, options=options))
    return out


def build_guest(project, manifest_path, outdir, log=print, block=None, mark='@'):
    """a manifest -> the container of its effect: the entry sdk.build makes for the firmware (the name with `mark` in front, so the list
    tells it apart) -> (container, entry, report)"""
    from core.library import MENUS, menu_index
    m = sdk.load_manifest(manifest_path)
    menu = menu_index(block if block is not None else m.get('menu', ''))
    if menu not in BLOCKS:
        raise ValueError('block %s: a guest goes in PRE WAH DST AMP NR EQ MOD DLY RVB (give "menu" in the manifest or --block)' % (block or m.get('menu')))
    mi, e, rep = sdk.build(manifest_path, project, outdir=outdir, log=log, menu=MENUS[menu])
    if mark and not e.name.startswith(mark):
        e.name = (mark + e.name)[:15]
        e.raw = None
    return container(e.pack(), menu), e, rep


def main():
    import argparse
    from core.project import GP150
    ap = argparse.ArgumentParser(description='a manifest -> the .vfx of its effect (send it with the specification\'s tools/upload.py)')
    ap.add_argument('manifest')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--block', help='the block (default: the manifest\'s "menu")')
    ap.add_argument('--no-mark', action='store_true', help='keep the name as it is (no "@" in front)')
    ap.add_argument('--fw', default=os.path.join(HERE, '..', '..', '..', '..', 'GP-150 Firmware V1.1.1.bin'))
    a = ap.parse_args()
    project = GP150.open(a.fw)
    with tempfile.TemporaryDirectory() as tmp:
        data, e, rep = build_guest(project, a.manifest, tmp, block=a.block, mark='' if a.no_mark else '@')
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(vfx_file(data), f, indent=2)
    where = ('fits any slot' if len(data) <= SNAP_ROOM else 'NAM slots only (more than the %d bytes of a SnapTone one)' % SNAP_ROOM
             if len(data) <= NAM_ROOM else '%d NAM slots, in parts' % -(-len(data) // (NAM_ROOM - PART_HEADER)))
    print('wrote %s: %r fxid %#010x, container %d bytes (code %d), %d knobs; %s' % (
        a.out, e.name, e.id, len(data), len(e.code), len(e.params), where))


if __name__ == '__main__':
    main()
