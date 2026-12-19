"""Screens of the pedal's own interface: the registry, swapping a screen for another, and screens written in C.

The app registers its screens at boot (UI init 0x17ea0): for each id, register(id, init, leave, tick) = 0x2a890,
with the three pointers loaded from that function's literal pool. Changing those literals changes what a screen id
runs, everywhere the app goes to that id. docs/telas.md has the screen manager.

A C screen (sdk/gp150_ui.h) is linked to run from the flash (XIP): it is appended to section b after the two runs
the bootloader copies (ITCM and SDRAM), so the boot copies exactly what it always did. The MPU leaves the flash
window executable (region 2: 0x60000000, 512 MB, XN = 0). The SDRAM run cannot grow instead: its tail is inside a
4 MB zero-init region (scatter-load: 0x8025bf58 + 0x430304), which the boot clears.
"""
import os
import struct
import subprocess
import tempfile

from . import sdk

APP_VERSION = 'V111'
UI_INIT, REGISTER = 0x17ea0, 0x2a890       # register(id, init, leave, tick)
SCAN = 0x200                               # UI init: the 15 calls fit in its first 0x200 bytes
SCREEN_MAGIC = 0x4e524353                  # "SCRN", gp_screen_t.magic
NAMES = {0x00: 'splash', 0x01: 'home', 0x02: 'chain edit', 0x06: 'global settings', 0x08: 'save',
         0x0a: 'tuner', 0x0b: 'both feet, long press'}
ALIGN = 0x100


def _bl_target(pc, h1, h2):
    s = (h1 >> 10) & 1
    j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
    off = (s << 24) | ((1 - (j1 ^ s)) << 23) | ((1 - (j2 ^ s)) << 22) | ((h1 & 0x3ff) << 12) | ((h2 & 0x7ff) << 1)
    if s:
        off -= 1 << 25
    return pc + 4 + off


def registry(project):
    """{id: {'init': (literal address, value), 'leave': ..., 'tick': ...}} read from the UI init's code"""
    if project.app.version != APP_VERSION:
        raise ValueError('the screen registry is mapped for the V1.1.1 app; this image has %s' % project.app.version)
    if getattr(project, 'model', 'GP-150') != 'GP-150':
        raise ValueError('the screen registry is mapped on the GP-150 app; this is a %s' % project.model)
    code = project.app.read(UI_INIT, SCAN)
    regs, out, pc = {}, {}, 0
    while pc < SCAN - 2:
        a = UI_INIT + pc
        h1 = struct.unpack_from('<H', code, pc)[0]
        if (h1 & 0xf800) == 0x4800:                                  # ldr rd, [pc, #imm]
            lit = ((a + 4) & ~3) + (h1 & 0xff) * 4
            regs[(h1 >> 8) & 7] = (lit, project.app.u32(lit))
        elif (h1 & 0xff00) == 0x2000:                                # movs r0, #imm
            regs['id'] = h1 & 0xff
        elif (h1 & 0xf800) == 0xf000:
            h2 = struct.unpack_from('<H', code, pc + 2)[0]
            if (h2 & 0xd000) == 0xd000 and _bl_target(a, h1, h2) == REGISTER:
                out[regs['id']] = {'init': regs[1], 'leave': regs[2], 'tick': regs[3]}
            regs = {}
            pc += 4
            continue
        pc += 2
    if len(out) != 15 or out.get(0x0a, {}).get('init', (0,))[0] != 0x180c8:      # literal place, not value: may be patched
        raise ValueError('screen registry not where V1.1.1 has it')
    return out


def describe(project):
    rows = []
    for i, r in sorted(registry(project).items()):
        rows.append('%#04x %-24s init %#010x  leave %#010x  tick %#010x   (literals at %#x)' % (
            i, NAMES.get(i, ''), r['init'][1], r['leave'][1], r['tick'][1], r['init'][0]))
    return '\n'.join(rows)


def _section_b(project):
    sec = project.fw.section('b')
    b = bytearray(project.fw.data('b'))
    f0, s0, _, f1, s1, _ = struct.unpack_from('<6I', b, 0x10)
    runs_end = max(f0 + s0, f1 + s1) - sec.flash                     # what the bootloader copies ends here
    return sec, b, runs_end


def _itcm_offset(b, flash_base):
    return struct.unpack_from('<I', b, 0x10)[0] - flash_base         # ITCM address -> section b offset


def point(project, b, screen_id, init, leave, tick):
    """rewrite the registry literals of screen_id inside section b (bytearray)"""
    r = registry(project)
    if screen_id not in r:
        raise ValueError('screen %#x is not registered (registered: %s)' % (
            screen_id, ', '.join('%#x' % i for i in sorted(r))))
    off = _itcm_offset(b, project.fw.section('b').flash)
    for k, v in (('init', init), ('leave', leave), ('tick', tick)):
        struct.pack_into('<I', b, r[screen_id][k][0] + off, v)


def swap(project, screen_id, to_id):
    """image where screen_id runs the handlers of the factory screen to_id"""
    r = registry(project)
    if to_id not in r:
        raise ValueError('screen %#x is not registered' % to_id)
    sec, b, _ = _section_b(project)
    point(project, b, screen_id, r[to_id]['init'][1], r[to_id]['leave'][1], r[to_id]['tick'][1])
    return project.fw.build({'b': bytes(b)})


# The factory home screen's stomp row (docs: fw_free_chain/docs/cadeia-matribox.md, "O modo stomp"): code in the app's SDRAM copy
# (run 1 of section b), patched to call gp_stomp_a / gp_stomp_b / gp_stomp_assigned of the chain screen. (VA, factory bytes, kind)
STOMP_SITES = [                       # (VA, the factory 8 bytes, the thunk of the chain screen that replaces them)
    (0x8000e5fc, 'f1f7c5fec8b12846', 'gp_stomp_assigned'),
    (0x8000e6a4, '07eb460058f82010', 'gp_stomp_a1'), (0x8000e734, '07eb460058f82010', 'gp_stomp_a2'),
    (0x8000e7a6, '08eb470059f82010', 'gp_stomp_b1'), (0x8000e7f0, '08eb470059f82010', 'gp_stomp_b2'),
]


def stomp_patch(project, b, syms):
    """patch (or, with no thunks in syms, restore) the stomp-row sites of section b (bytearray); syms: the screen's symbols"""
    sec = project.fw.section('b')
    f0, s0, d0, f1, s1, d1 = struct.unpack_from('<6I', b, 0x10)
    if d1 != 0x80000000:
        raise ValueError('the app copy to SDRAM is not where V1.1.1 has it')
    for va, orig, name in STOMP_SITES:
        off = (f1 - sec.flash) + (va - d1)
        have = bytes(b[off:off + 8])
        mine = have[:2] == b'\xdf\xf8'                                 # ldr.w pc, [pc, #..]: a previous build's
        if not mine and have.hex() != orig:
            raise ValueError('the stomp row code at %#x is not what V1.1.1 has' % va)
        if name in syms:
            imm = 0 if va % 4 == 0 else 2                            # the literal follows the instruction: Align(PC, 4) + imm
            b[off:off + 8] = struct.pack('<HHI', 0xF8DF, 0xF000 | imm, syms[name] | 1)
        else:
            b[off:off + 8] = bytes.fromhex(orig)

LINKER = '''
SECTIONS {
  . = %#x;
  .text : { KEEP(*(.screen)) KEEP(*(.stomp*)) *(.text*) *(.rodata*) }
  .data : { *(.data*) }
  .bss : { *(.bss*) *(COMMON) }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) }
}
'''


def compile_screen(source, org, outdir, cflags=()):
    """compile + link a C screen at `org` (an XIP address); returns (code bytes, gp_screen_t, elf path)"""
    zig = sdk.find_zig()
    flags = [f for f in sdk.CFLAGS if f != '-O2'] + ['-Os', '-I', sdk.SDK] + list(cflags)
    obj = os.path.join(outdir, 'screen.o')
    r = subprocess.run([zig, 'cc'] + flags + ['-c', source, '-o', obj], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('compile failed: %s\n%s' % (source, r.stderr))
    ld = os.path.join(outdir, 'screen.ld')
    with open(ld, 'w') as f:
        f.write(LINKER % org)
    elf = os.path.join(outdir, 'screen.elf')
    r = subprocess.run([zig, 'ld.lld', '-T', ld, '--gc-sections', '--undefined=gp_screen', '-o', elf, obj],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('link failed:\n%s' % r.stderr)
    secs, syms = sdk.read_elf(elf)
    for n in ('.data', '.bss'):
        if secs.get(n, {}).get('size'):
            raise ValueError('%d bytes of static data (%s): a screen runs from the flash and has no RAM; keep its '
                             'state in ctx (SCREEN_STATE)' % (secs[n]['size'], n))
    text = secs.get('.text')
    if not text or text['addr'] != org or syms.get('gp_screen') != org:
        raise ValueError('the source needs exactly one SCREEN(init, leave, tick)')
    magic, init, leave, tick = struct.unpack_from('<4I', text['data'], 0)
    if magic != SCREEN_MAGIC or not all(f & 1 for f in (init, leave, tick)):
        raise ValueError('gp_screen is not a SCREEN(init, leave, tick)')
    return text['data'], (init, leave, tick), elf


def build(project, source, screen_id, cflags=(), log=print, extra=()):
    """image where screen_id runs the C screen in `source`; returns (image bytes, info dict). `extra`: more screens,
    [(source, id)], linked one after the other in the same place (the chain editor and the EQ screen)"""
    registry(project)                                                # refuses another app version
    sec, b, runs_end = _section_b(project)
    room = project.fw.flash_limit('b')
    from . import icons
    from fw_free_chain import chain
    hook = chain.find_hook(b, runs_end)                              # the chain hook stays where it is linked
    if hook:
        runs_end = hook[0] + hook[1]
    from fw_vfx import listext
    lx = listext.find_blob(b, runs_end)                              # so does the VFX list hook (after it)
    if lx:
        runs_end = lx[0] + lx[1]
    at = (runs_end + ALIGN - 1) & ~(ALIGN - 1)                       # a previous screen there is replaced
    cflags = list(cflags)
    if hook:                                                         # the chain editor's memory meter: the pools' sizes
        lib = project.library
        if chain.uses_chain(lib):
            pools = chain.pool_ranges(project.windows, chain.pooled_menus(lib))
            for k, n in enumerate(('CODE', 'IRAM', 'SRAM')):
                cflags.append('-DMEM_POOL_%s=%du' % (n, sum(hi - lo for lo, hi in pools[k])))
    b = b[:runs_end] + bytes(at - runs_end)
    infos = []
    stomp = {}
    with tempfile.TemporaryDirectory() as tmp:
        icons.header(tmp, project.app)
        for k, (src, sid) in enumerate([(source, screen_id)] + list(extra)):
            at = (len(b) + ALIGN - 1) & ~(ALIGN - 1)
            b = b + bytes(at - len(b))
            org = 0x60000000 + sec.flash + at
            sub = os.path.join(tmp, 'screen%d' % k)
            os.makedirs(sub)
            code, (init, leave, tick), elf = compile_screen(src, org, sub, cflags + ['-I', tmp])
            stomp.update(sdk.read_elf(elf)[1])
            if at + len(code) > room:
                raise ValueError('screen is %d bytes, section b has room for %d after its runs' % (len(code), room - at))
            b = b + code
            point(project, b, sid, init, leave, tick)
            infos.append(dict(org=org, size=len(code), init=init, leave=leave, tick=tick, offset=at))
            log('screen %#x -> %s: %d bytes at %#x (XIP), init %#x leave %#x tick %#x' % (
                sid, os.path.basename(src), len(code), org, init, leave, tick))
    stomp_patch(project, b, stomp)
    info = dict(infos[0])
    info['extra'] = infos[1:]
    return project.fw.build({'b': bytes(b)}), info
