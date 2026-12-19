"""core - effect-library tools for the Valeton GP-150 firmware.

  python -m core info     <fw.bin>                      container, app, menu windows
  python -m core list     <fw.bin> [MENU] [-p]          the effects, per menu (-p: parameters)
  python -m core export   <fw.bin> <out.json>           the whole library as JSON
  python -m core apply    <fw.bin> <recipe.json> -o <out.bin> [--force-lengths]
  python -m core diff     <a.bin> <b.bin>               what changed between two libraries
  python -m core slots    <fw.bin> <MENU> <effect> [--to MENU]  free chain: the slots it can be copied to
  python -m core fx       <fw.bin> <manifest.json>       build + check a C effect (sdk/), no firmware written
  python -m core emu      <fw.bin> <MENU> <effect> [param=value ...] [--bypass] [--blocks N]
  python -m core probe    [--device GP-150]              level of each input channel (find the dry guitar)
  python -m core live     <fw.bin> MENU:Effect ... [--fx manifest.json] [--in-ch N]
                             play through the effects in real time (the ARM code, emulated)
  python -m core web      <fw.bin> [MENU:Effect ...] [--fx manifest.json] [--perf] [--port 8150]
                             live mode with a web page to edit the chain and the knobs
  python -m core render   <fw.bin> MENU:Effect ... [--fx manifest.json] -i in.wav -o out.wav
  python -m core selftest <fw.bin>                      every check that needs no device
  python -m core ui-shot  <fw.bin> <out.png> [--screen N] [--keys 8+9,...] [--enc 0:1] [--scale N]
                             the pedal's own interface, booted in emulation, as a screenshot
  python -m core ui-live  <fw.bin> [--recipe r.json] [--screen-c screen.c --id 0x0a]   the interface in a window, interactive
  python -m core screens  <fw.bin>                      the screen registry
  python -m core screen-swap  <fw.bin> <out.bin> --id 0x0a --to 0x06    a screen id runs another screen
  python -m core screen-build <fw.bin> <screen.c> <out.bin> --id 0x0a  a screen written in C

The firmware is always the user's choice (.bin of a GP-150 or GP-180 from the manufacturer's site): pass the path, or set $GP150_FW.
Nothing here opens a MIDI port or talks to the pedal.
"""
import argparse
import hashlib
import importlib
import json
import math
import os
import struct
import sys
import time

from . import htfw, recipe
from .library import MENUS, SPECIAL_MENUS, Library, diff, menu_index
from .project import GP150

HERE = os.path.dirname(os.path.abspath(__file__))
# No firmware is assumed: the user picks the file (GP-150 or GP-180, the current one from the manufacturer's site).
# $GP150_FW is only a shortcut for the same choice; without it every command needs the path on the command line.
DEFAULT_FW = os.environ.get('GP150_FW', '')


def _need_fw(path):
    path = path or DEFAULT_FW
    if not path:
        raise SystemExit('informe o firmware (.bin oficial da GP-150 ou GP-180, baixado do site do fabricante) '
                         'ou defina GP150_FW')
    return path


def _open(path):
    return GP150.open(_need_fw(path))


def cmd_info(a):
    print(_open(a.fw).summary())


def cmd_list(a):
    p = _open(a.fw)
    menus = [menu_index(a.menu)] if a.menu else range(len(p.library.menus))
    for m in menus:
        row = p.library.menus[m]
        note = '  [%s]' % SPECIAL_MENUS[m] if m in SPECIAL_MENUS else ''
        print('%s (%d)%s' % (MENUS[m], len(row), note))
        for k, e in enumerate(row):
            print('  %2d %-16s %-12s id=%08x cost=%-3d code=%#06x const=%#06x' % (
                k, e.name, e.category, e.id, e.cost, len(e.code), len(e.const)))
            if a.params:
                for q in e.params:
                    print('       %-12s %8g..%-8g step %-6g default %-8g idx %-2d fmt %02x/%02x/%02x' % (
                        q.name, q.min, q.max, q.step, q.default, q.idx, q.f1, q.f2, q.f3))


def cmd_export(a):
    p = _open(a.fw)
    out = dict(firmware=dict(model=p.fw.model, version=p.fw.version,
                             sha256=hashlib.sha256(p.fw.blob).hexdigest()),
               windows=[dict(w.as_dict(), name=MENUS[w.menu]) for w in p.windows],
               menus=[dict(menu=MENUS[m], effects=[dict(e.as_dict(), position=k) for k, e in enumerate(row)])
                      for m, row in enumerate(p.library.menus)])
    with open(a.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    print('wrote %s (%d effects)' % (a.out, sum(len(r) for r in p.library.menus)))


def cmd_apply(a):
    p = _open(a.fw)
    r = recipe.load(a.recipe)
    lib, log, warn = recipe.apply(p.library, r, project=p)
    for line in log:
        print('  ' + line)
    data, w2 = p.build(lib, force_lengths=a.force_lengths)
    for line in warn + w2:
        print('  warning: ' + line)
    check = htfw.Firmware(data)
    bad = [t for t, ok in check.verify() if not ok]
    if bad:
        sys.exit('internal error: rebuilt image fails CRC on %s' % bad)
    Library(check.data('d'))                       # re-parse what will be flashed
    with open(a.out, 'wb') as f:
        f.write(data)
    print('wrote %s (%d bytes, library %#x bytes, sha256 %s)' % (
        a.out, len(data), check.section('d').len, hashlib.sha256(data).hexdigest()[:16]))


def cmd_diff(a):
    la, lb = _open(a.a).library, _open(a.b).library
    d = diff(la, lb)
    print('\n'.join(d) if d else 'same effects, same order, same names')


def cmd_emu(a):
    from . import emu
    p = _open(a.fw)
    m = menu_index(a.menu)
    e = p.library.find(m, a.effect)
    settings = dict(kv.split('=', 1) for kv in a.settings)
    r = emu.run(e, p.window(m), p.app, settings={k: float(v) for k, v in settings.items()},
                enabled=not a.bypass, freq=a.freq, blocks=a.blocks)
    print('%s/%s: rms in %.4f -> L %.4f R %.4f  (%+.1f dB)  finite=%s  RAM ocram %d / sdram %d bytes' % (
        MENUS[m], e.name, r['rms_in'], r['rms_l'], r['rms_r'],
        20 * __import__('math').log10(max(r['rms_l'], 1e-9) / r['rms_in']), r['finite'], *r['ram']))


def cmd_slots(a):
    from . import emu, reloc
    p = _open(a.fw)
    m = menu_index(a.menu)
    e = p.library.find(m, a.effect)
    src = p.window(m)
    an = reloc.analyze(e, src)
    rams = [emu.run(e, src, p.app, blocks=32, settings=s)['ram'] for s in ({}, {q.name: q.max for q in e.params})]
    need = reloc.needs(e, src, an, tuple(max(x) for x in zip(*rams)))
    print('%s/%s needs code %d, OCRAM %d, SDRAM %d bytes; %d references, %d calls into the app' % (
        MENUS[m], e.name, need['code'], need['iram'], need['sram'], len(an.refs), len(an.calls)))
    targets = [menu_index(t) for t in a.to] if a.to else [d for d in range(len(MENUS)) if d not in reloc.SPECIAL]
    for d in targets:
        if d == m:
            continue
        w = p.window(d)
        try:
            pl = reloc.plan(e, src, w, need)
        except reloc.RelocError as ex:
            print('  %-4s no   (%s)' % (MENUS[d], str(ex).replace('does not fit: ', '')))
            continue
        probs = reloc.verify(e, src, reloc.relocate(e, src, w, an, pl), w, p.app, blocks=24,
                             windows=p.windows)
        how = '' if not pl.fold else ', ' + pl.layout['sram']
        print('  %-4s %s' % (MENUS[d], 'FAIL ' + probs[0] if probs else 'yes  (identical in the emulator%s)' % how))


def cmd_fx(a):
    from . import sdk
    p = _open(a.fw)
    m, e, rep = sdk.build(a.manifest, p)
    u = rep['usage']
    print('%s/%s  id %s' % (MENUS[m], e.name, rep['id']))
    print('  code   %6d / %6d bytes (ITCM %#x)' % (u['code'], u['code_cap'], p.window(m).code))
    print('  OCRAM  %6d / %6d bytes   SDRAM %d / %d bytes' % (u['ocram'], u['ocram_cap'], u['sdram'], u['sdram_cap']))
    print('  cost   %d   (estimate %d from ~%d emulated instructions per block)' % (e.cost, rep['cost_estimate'],
                                                                                   rep['instr_per_block']))
    for n in rep['notes']:
        print('  ' + n)
    print('  checks passed: runs, finite at every knob extreme, bypass is transparent')
    print('  ELF: %s' % rep['elf'])


def _chain(a):
    from . import live
    p = _open(a.fw)
    return live.build_chain(p, a.effects, a.fx or (), a.in_gain, a.out_gain)


def cmd_probe(a):
    from . import live
    if a.devices:
        print('\n'.join(live.devices()))
        return
    live.probe(a.device, a.seconds)


def cmd_live(a):
    from . import live
    if a.devices:
        print('\n'.join(live.devices()))
        return
    ch = _chain(a)
    o = [int(x) for x in a.out_ch.split(',')]
    with live.PerformanceProfile(a.perf):
        live.live(ch, a.device, a.in_ch, (o[0], o[1]), a.out_device, a.block)


def cmd_web(a):
    from . import live, web
    p = _open(a.fw)
    ch = live.build_chain(p, a.effects, a.fx or (), a.in_gain, a.out_gain, allow_empty=True)
    o = [int(x) for x in a.out_ch.split(',')]
    eng = live.Engine(ch, a.device, a.in_ch, (o[0], o[1]), a.out_device, a.block)
    print(eng.description)
    session = web.Session(p, ch, eng, a.fx or ())
    with live.PerformanceProfile(a.perf):
        eng.start()
        try:
            web.serve(session, a.port, not a.no_browser, a.host)
        finally:
            if session.engine:                       # the page may have switched to another engine
                session.engine.stop()
    print('fim. falhas de áudio: %d' % (session.engine.stats['xruns'] if session.engine else 0))


def cmd_render(a):
    from . import live
    live.render(_chain(a), a.input, a.output, a.tail)


FLASH_REF_CAPTURE = os.environ.get('GP150_FLASH_CAPTURE') or os.path.normpath(os.path.join(
    HERE, '..', '..', '..', '..', '..', '..', 'webapp_valeton', 'reverse_valeton', 'captures', 'firmware-updagrade.pcapng'))
FLASH_REF_BIN = os.environ.get('GP150_FLASH_REF_BIN') or os.path.normpath(os.path.join(
    HERE, '..', 'build', 'GP-150_V1.1.1_primeiro-teste.bin'))


def _flash_golden(log=print):
    """the generator against the reference capture; nothing is sent to a pedal without this"""
    from . import flash, htfw
    for p, what in ((FLASH_REF_CAPTURE, 'reference capture ($GP150_FLASH_CAPTURE)'),
                    (FLASH_REF_BIN, 'image flashed in it ($GP150_FLASH_REF_BIN)')):
        if not os.path.exists(p):
            raise SystemExit('flash: %s not found: %s' % (what, p))
    ok, det = flash.golden(FLASH_REF_CAPTURE, htfw.Firmware(open(FLASH_REF_BIN, 'rb').read()))
    if not ok:
        raise SystemExit('flash: golden test FAILED, refusing to talk to the pedal:\n' + det)
    log('golden test: ' + det)


def cmd_flash_golden(a):
    from . import flash, htfw
    ok, det = flash.golden(a.capture, htfw.Firmware(open(a.fw, 'rb').read()))
    print(('ok: ' if ok else 'FAILED: ') + det)
    return 0 if ok else 1


def _flash_device(wait=15.0):
    from . import flash
    try:
        return flash.open_device(wait)
    except flash.DeviceError as e:
        raise SystemExit('flash: %s' % e)


def _trace_file(tag):
    work = os.path.join(HERE, '..', '.local', 'work')
    os.makedirs(work, exist_ok=True)
    return os.path.normpath(os.path.join(work, '%s-%s.txt' % (tag, time.strftime('%Y%m%d-%H%M%S'))))


def cmd_flash_hello(a):
    """SYNC + open, what the Suite sends on connect: read-only, works in both modes"""
    from . import flash
    dev = _flash_device()
    tr = _trace_file('hello')
    print('pedal %s on %s (trace %s)' % (flash.pedal_usb(), dev, tr))
    with open(tr, 'w') as t:
        link = flash.Link(dev, trace=t)
        try:
            if not link.sync():
                print('no answer to SYNC'); return 1
            print('SYNC answered')
            m = link.transact('open', flash.msg_open(), 0x1070)
            print('open answered: grp %04x cmd %04x body %s' % (m[0], m[1], m[2].hex(' ')))
            link._pump(0.5)
            extra = link.drain_messages()
            if extra:
                print('%d more message(s) from the pedal: %s' % (len(extra), ', '.join(p.hex(' ')[:40] for _, p in extra)))
        finally:
            link.close()
    return 0


def cmd_flash(a):
    from . import flash, htfw
    blob = open(a.fw, 'rb').read()
    fw = htfw.Firmware(blob)
    flash.check_image(fw)
    print('image %s: %s %s, sections %s, CRCs ok' % (os.path.basename(a.fw), fw.model, fw.version,
                                                     ' '.join('%s:%#x' % (s.tag, s.len) for s in fw.sections)))
    _flash_golden()
    mode = flash.pedal_usb()
    if mode not in (flash.PID_NORMAL, flash.PID_BOOT):
        raise SystemExit('flash: pedal not found on USB (or unknown mode %s)' % mode)
    if mode == flash.PID_NORMAL and not a.enter:
        raise SystemExit('flash: the pedal is in normal mode. Add --enter to send it into update mode first, '
                         'or enter update mode with the footswitch at power-on.')
    dev = _flash_device()
    total = sum((s.len + flash.BLOCK - 1) // flash.BLOCK for s in fw.sections)
    print('pedal: %s on %s; %d blocks of 4 KB to send (~%d min)' % (
        'normal' if mode == flash.PID_NORMAL else 'bootloader', dev, total, max(1, total * 0.16 // 60 + 2)))
    if not a.yes:
        if input('write this firmware to the pedal? type "yes": ').strip().lower() != 'yes':
            raise SystemExit('cancelled')
    tr = _trace_file('flash')
    print('trace: %s' % tr)
    with open(tr, 'w') as t:
        if mode == flash.PID_NORMAL:
            print('asking the pedal to enter update mode')
            if not flash.enter_update(blob, dev, trace=t):
                raise SystemExit('flash: the pedal did not come back in update mode (84ef:0187) within 20 s')
            dev = _flash_device()
            print('pedal in update mode on %s' % dev)
            time.sleep(2.0)

        last = [0.0]

        def progress(done, total, tag, elapsed):
            now = time.monotonic()
            if now - last[0] < 1.0 and done != total:
                return
            last[0] = now
            if tag == 'BT/PD':
                print('\r  BT/PD: %3d%%                                  ' % done, end='', flush=True)
            else:
                eta = elapsed / done * (total - done) if done else 0
                print('\r  %s  %4d/%d blocks  %5.1f%%  %3.0f s left ' % (tag, done, total, 100.0 * done / total, eta),
                      end='', flush=True)

        try:
            ok = flash.flash(fw, dev, log=lambda s: print('\n' + s), trace=t, progress=progress)
        except Exception as e:
            print()
            raise SystemExit('flash: FAILED: %s\nThe bootloader is never written by an update: power-cycle the pedal '
                             '(it comes back in update mode) and run gp flash again. Trace: %s' % (e, tr))
    print()
    print('waiting for the pedal to come back in normal mode')
    for _ in range(120):
        if flash.pedal_usb() == flash.PID_NORMAL:
            print('done: pedal back in normal mode (84ef:0186)')
            return 0
        time.sleep(1)
    print('the pedal did not come back in normal mode within 2 minutes (USB: %s)' % flash.pedal_usb())
    return 0 if ok else 1


def cmd_selftest(a):
    path = _need_fw(a.fw)
    blob = open(path, 'rb').read()
    ok = True

    def check(name, cond, detail=''):
        nonlocal ok
        ok &= bool(cond)
        print('  %-4s %s%s' % ('ok' if cond else 'FAIL', name, ('  ' + detail) if detail else ''))

    p = GP150(blob)
    print('%s %s' % (p.fw.model, p.fw.version))
    v = p.fw.verify()
    check('section and whole-file CRCs', all(x for _, x in v), ' '.join('%s:%s' % (t, 'ok' if x else 'BAD') for t, x in v))
    try:
        rebuilt = p.fw.build()
        check('container round trip (unpack, LZO re-pack, seal) is byte-identical', rebuilt == blob,
              'sha256 %s' % hashlib.sha256(rebuilt).hexdigest()[:16])
    except RuntimeError as ex:
        check('container round trip', False, str(ex))
    lib = p.library
    n = sum(len(r) for r in lib.menus)
    check('library parses', n > 0, '%d effects in %d menus' % (n, len(lib.menus)))
    check('library round trip is byte-identical', lib.pack() == lib.original)
    for _, _, e in lib.entries():                 # force a regenerated header for every entry
        e.raw = None
        e._sig = None
    regen = Library(lib.pack())
    same = all(a2.name == b2.name and a2.id == b2.id and a2.code == b2.code and a2.const == b2.const and
               [q.as_dict() for q in a2.params] == [q.as_dict() for q in b2.params]
               for (_, _, a2), (_, _, b2) in zip(GP150(blob).library.entries(), regen.entries()))
    check('every entry rebuilt from its fields parses back the same', same)
    p = GP150(blob)
    check('menu window table found in the app', len(p.windows) == 12, 'at %#x' % p.windows_at)
    err, warn = p.validate()
    check('factory library passes validation', not err, '; '.join(err[:3]))
    try:
        from . import emu
    except ImportError:
        print('  skip emulator checks (pip install unicorn)')
        return 0 if ok else 1
    vol = p.library.menus[11][0]
    r = emu.run(vol, p.window(11), p.app, settings={'Volume': 50}, blocks=320)
    check('emulator: VOL at 50 halves the signal', abs(r['rms_l'] / r['rms_in'] - 0.5) < 0.01,
          'gain %.4f' % (r['rms_l'] / r['rms_in']))
    r = emu.run(vol, p.window(11), p.app, settings={'Volume': 50}, blocks=320, enabled=False)
    check('emulator: VOL bypassed is unity', abs(r['rms_l'] / r['rms_in'] - 1) < 0.01,
          'gain %.4f' % (r['rms_l'] / r['rms_in']))
    from . import cab
    irs = cab.factory(p.fw)
    x = emu.ModuleEmu(p.library.menus[6][0], p.window(6), p.app, measure=False)
    name, _, ir = irs[16]
    cab.load(x, ir)
    x.set('Precision', 1)
    x.init()
    out = []
    for b in range(32):
        l, _r = x.process([0.5 if (b, i) == (0, 0) else 0.0 for i in range(64)])
        out += l
    ref = [v / 8388608.0 for v in struct.unpack('<2048i', ir)]
    num = sum(a * b for a, b in zip(out, ref))
    corr = num / math.sqrt(sum(a * a for a in out[:2048]) * sum(b * b for b in ref))
    check('emulator: CAB IR impulse comes out as the factory response (%d cabinets)' % len(irs),
          len(irs) == 35 and corr > 0.99, '%s corr %.4f' % (name, corr))
    fails = []
    for m, k, e in p.library.entries():
        if m in SPECIAL_MENUS or e.name == 'None':
            continue
        try:
            r = emu.run(e, p.window(m), p.app, blocks=8)
            if not r['finite']:
                fails.append('%s/%s: non-finite output' % (MENUS[m], e.name))
        except RuntimeError as ex:
            fails.append('%s/%s: %s' % (MENUS[m], e.name, ex))
    check('emulator: every factory effect runs Init + 8 blocks with finite output', not fails,
          '; '.join(fails[:4]) + (' (+%d)' % (len(fails) - 4) if len(fails) > 4 else ''))
    # free chain: Valeton ships some effects linked for two menus (DST and PRE); re-linking ours must
    # give the module they built, sample for sample
    from . import reloc
    worst = []
    for name in ('OD 9', 'Boost'):
        a2, b2 = p.library.find(2, name), p.library.find(0, name)
        ne = reloc.relocate(a2, p.window(2), p.window(0))
        ma, mb = emu.ModuleEmu(ne, p.window(0), p.app, measure=False), emu.ModuleEmu(b2, p.window(0), p.app, measure=False)
        ma.init()
        mb.init()
        for bk in range(16):
            xb = emu.sine(220, 64, 0.5, bk * 64)
            if ma.process(xb) != mb.process(xb):
                worst.append(name)
                break
    check("free chain: DST OD 9 / Boost re-linked for PRE match Valeton's own PRE builds", not worst, ', '.join(worst))
    probs = reloc.verify(p.library.find(10, 'Room'), p.window(10),
                         reloc.relocate(p.library.find(10, 'Room'), p.window(10), p.window(8)), p.window(8), p.app,
                         blocks=8, windows=p.windows)
    check('free chain: RVB Room moved to the MOD slot is identical and isolated', not probs, '; '.join(probs[:2]))
    try:
        vibe = p.library.find(8, 'Vibe')
        _e, rep = reloc.move(vibe, p.window(8), p.window(1), p.app, windows=p.windows)
        check('free chain: MOD Vibe in the WAH slot (no SDRAM: constants after the code)',
              not _e.const and rep['layout']['sram'] == 'const -> code')
    except reloc.RelocError as ex2:
        check('free chain: MOD Vibe in the WAH slot', False, str(ex2)[:200])
    from . import sdk
    try:
        sdk.find_zig()
    except RuntimeError:
        print('  skip SDK checks (no Zig)')
        return 0 if ok else 1
    ex = os.path.join(HERE, '..', '..', '..', 'examples', 'fx', 'labtrem', 'labtrem.json')
    try:
        m, e, rep = sdk.build(ex, p, log=lambda s: None)
        lib = Library(p.library.pack())
        lib.add(m, e, 1)
        img, _ = p.build(lib)
        again = GP150(img)
        got = again.library.find(m, e.name)
        check('SDK: example builds, passes its checks, and survives a firmware rebuild',
              got.code == e.code and got.init == e.init, '%s cost %d, image %d bytes' % (e.name, e.cost, len(img)))
    except (RuntimeError, ValueError) as ex2:
        check('SDK: example builds', False, str(ex2)[:200])
    return 0 if ok else 1


def cmd_ui_shot(a):
    from . import uiemu
    p = _open(a.fw)
    t = time.time()
    u = uiemu.UiEmu(p)
    u.run_to(int(a.screen, 0), settle_ms=a.settle_ms, wall_s=a.timeout)
    for k in filter(None, (a.keys or '').split(',')):       # bit[+bit][:hold_ms], 9:2000 = hold B, 8+9 = both feet
        bits, _, ms = k.partition(':')
        bits = tuple(int(x) for x in bits.split('+'))
        for bit in bits:
            if bit not in u.t.key_bits:
                raise ValueError('key bit %s: the %s has %s' % (bit, p.model, ', '.join(map(str, u.t.key_bits))))
        u.tap(bits, hold_ms=int(ms or 120))
    for k in filter(None, (a.enc or '').split(',')):        # enc:steps, after the keys
        enc, _, steps = k.partition(':')
        u.turn(int(enc), int(steps or 1))
    u.png(a.out, scale=a.scale)
    print('wrote %s: screen %#x at %.1f s of emulated time, %d LVGL flushes, %.0f s' % (
        a.out, u.screen(), u.now_ms() / 1000, u.flushes, time.time() - t))


def cmd_ui_live(a):
    from . import uilive
    nam = {}
    for spec in a.nam or []:                     # SLOT=FILE.vfx[:NAME]
        slot, _, rest = spec.partition('=')
        path, _, name = rest.partition(':')
        with open(path, 'rb') as f:
            nam[int(slot)] = (f.read(), name or os.path.splitext(os.path.basename(path))[0][:10])
    uilive.Window(a.fw, screen_c=a.screen_c, screen_id=int(a.id, 0), scale=a.scale, screen=int(a.screen, 0),
                  recipe=a.recipe, stomp=a.stomp, nam=nam or None).run()


def cmd_screens(a):
    from . import screens
    print(screens.describe(_open(a.fw)))


def cmd_screen_swap(a):
    from . import screens
    img = screens.swap(_open(a.fw), int(a.id, 0), int(a.to, 0))
    with open(a.out, 'wb') as f:
        f.write(img)
    print('wrote %s: screen %s runs the handlers of screen %s' % (a.out, a.id, a.to))


def cmd_screen_build(a):
    from . import screens
    img, _ = screens.build(_open(a.fw), a.source, int(a.id, 0))
    with open(a.out, 'wb') as f:
        f.write(img)
    print('wrote %s' % a.out)


def _stop_like_ctrl_c():
    """SIGTERM (kill) and SIGHUP (terminal closed) end live/web like Ctrl+C does, so the audio
    stream is closed and the power profile put back instead of being left on performance"""
    import signal

    def handler(signum, frame):
        raise KeyboardInterrupt
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, handler)


def main(argv=None):
    try:                                    # optional: with it, the commands also read the images it builds
        importlib.import_module('fw_free_chain.chain')
    except ModuleNotFoundError:
        pass
    ap = argparse.ArgumentParser(prog='core', description=__doc__.split('\n')[0])
    sp = ap.add_subparsers(dest='cmd', required=True)
    s = sp.add_parser('info'); s.add_argument('fw', nargs='?'); s.set_defaults(f=cmd_info)
    s = sp.add_parser('list'); s.add_argument('fw', nargs='?'); s.add_argument('menu', nargs='?')
    s.add_argument('-p', '--params', action='store_true'); s.set_defaults(f=cmd_list)
    s = sp.add_parser('export'); s.add_argument('fw'); s.add_argument('out'); s.set_defaults(f=cmd_export)
    s = sp.add_parser('apply'); s.add_argument('fw'); s.add_argument('recipe'); s.add_argument('-o', '--out', required=True)
    s.add_argument('--force-lengths', action='store_true',
                   help='allow names longer than any factory name (UI buffer sizes not yet measured)')
    s.set_defaults(f=cmd_apply)
    s = sp.add_parser('diff'); s.add_argument('a'); s.add_argument('b'); s.set_defaults(f=cmd_diff)
    s = sp.add_parser('slots'); s.add_argument('fw'); s.add_argument('menu'); s.add_argument('effect')
    s.add_argument('--to', action='append', default=[]); s.set_defaults(f=cmd_slots)
    s = sp.add_parser('emu'); s.add_argument('fw'); s.add_argument('menu'); s.add_argument('effect')
    s.add_argument('settings', nargs='*'); s.add_argument('--bypass', action='store_true')
    s.add_argument('--freq', type=float, default=220.0)
    s.add_argument('--blocks', type=int, default=375, help='64-frame blocks to run (375 = 0.5 s)')
    s.set_defaults(f=cmd_emu)
    s = sp.add_parser('fx'); s.add_argument('fw'); s.add_argument('manifest'); s.set_defaults(f=cmd_fx)
    s = sp.add_parser('probe'); s.add_argument('--device', default='GP-150')
    s.add_argument('--seconds', type=float, default=20.0); s.add_argument('--devices', action='store_true')
    s.set_defaults(f=cmd_probe)
    for name, fn in (('live', cmd_live), ('web', cmd_web), ('render', cmd_render)):
        s = sp.add_parser(name); s.add_argument('fw'); s.add_argument('effects', nargs='*', help='MENU:Effect')
        s.add_argument('--fx', action='append', help='C effect manifest, built on the fly (repeatable)')
        s.add_argument('--in-gain', type=float, default=0.0, help='dB'); s.add_argument('--out-gain', type=float, default=0.0)
        s.set_defaults(f=fn)
        if name in ('live', 'web'):
            s.add_argument('--device', default='GP-150')
            s.add_argument('--in-ch', type=int, default=2, help='input channel with the dry guitar (GP-150: 2)')
            s.add_argument('--out-device', help='e.g. "default" for the PC output (default: the same device)')
            s.add_argument('--out-ch', default='1,2'); s.add_argument('--block', type=int, default=512, help='frames per audio callback (512 = 10.7 ms)')
            s.add_argument('--devices', action='store_true')
            s.add_argument('--perf', action='store_true',
                           help='performance power profile while playing, the previous one restored after')
            if name == 'web':
                s.add_argument('--port', type=int, default=8150)
                s.add_argument('--host', default='127.0.0.1', help='address to listen on (0.0.0.0 = the whole network)')
                s.add_argument('--no-browser', action='store_true', help='do not open the page')
        else:
            s.add_argument('-i', '--input', required=True); s.add_argument('-o', '--output', required=True)
            s.add_argument('--tail', type=float, default=2.0, help='seconds of silence appended (reverb/delay tails)')
    s = sp.add_parser('selftest'); s.add_argument('fw', nargs='?'); s.set_defaults(f=cmd_selftest)
    s = sp.add_parser('ui-shot', help="the pedal's own screen, run in emulation, saved as PNG")
    s.add_argument('fw'); s.add_argument('out')
    s.add_argument('--screen', default='1', help='screen id to wait for (registry: 0 splash, 1 home)')
    s.add_argument('--settle-ms', type=int, default=1500, help='emulated ms to run after it appears')
    s.add_argument('--timeout', type=float, default=300, help='wall-clock limit in seconds')
    s.add_argument('--keys', help='keys pressed after the screen appears: bit[:ms],... '
                   '(8 = footswitch A, 9 = footswitch B; 9:2000 = hold B, stomp mode; 8+9 = both feet, the tuner). '
                   'See docs/controles.md')
    s.add_argument('--enc', help='encoder turns after the keys: enc:steps,... (enc 0..3, steps signed)')
    s.add_argument('--scale', type=int, default=1); s.set_defaults(f=cmd_ui_shot)
    s = sp.add_parser('ui-live', help="the pedal's interface in an interactive window (emulated)")
    s.add_argument('fw'); s.add_argument('--screen-c', help='C screen built in on the fly (F5 rebuilds it)')
    s.add_argument('--id', default='0x0a', help='screen id the C screen replaces (default 0x0a, the tuner)')
    s.add_argument('--screen', default='1', help='screen to boot to before handing over (default 1, home)')
    s.add_argument('--recipe', help='build the image from the firmware + this recipe (F5 rebuilds it)')
    s.add_argument('--stomp', action='store_true', help='start in stomp mode (foot B held on the home screen)')
    s.add_argument('--nam', action='append', metavar='SLOT=FILE.vfx[:NAME]',
                   help='a .vfx in the emulated NAM slot 1..20 (repeat), there before the boot: the v5 guests of fw_vfx/listext.py join the lists')
    s.add_argument('--scale', type=int, default=2); s.set_defaults(f=cmd_ui_live)
    s = sp.add_parser('screens', help="the interface's screen registry (id -> init, leave, tick)")
    s.add_argument('fw'); s.set_defaults(f=cmd_screens)
    s = sp.add_parser('screen-swap', help='make a screen id run the handlers of another screen (docs/telas.md)')
    s.add_argument('fw'); s.add_argument('out'); s.add_argument('--id', required=True, help='screen to replace, e.g. 0x0a (tuner)')
    s.add_argument('--to', required=True, help='screen whose handlers it runs, e.g. 0x06'); s.set_defaults(f=cmd_screen_swap)
    s = sp.add_parser('screen-build', help='a screen written in C (sdk/gp150_ui.h) in place of a screen id')
    s.add_argument('fw'); s.add_argument('source'); s.add_argument('out')
    s.add_argument('--id', required=True, help='screen to replace, e.g. 0x0a (tuner)'); s.set_defaults(f=cmd_screen_build)
    s = sp.add_parser('flash', help='write a firmware image to the pedal over raw MIDI (native, no Suite)')
    s.add_argument('fw'); s.add_argument('--yes', action='store_true', help='do not ask for confirmation')
    s.add_argument('--enter', action='store_true', help='if the pedal is in normal mode, send it into update mode first')
    s.set_defaults(f=cmd_flash)
    s = sp.add_parser('flash-golden', help='compare the generated update with a USB capture of a real one')
    s.add_argument('capture'); s.add_argument('fw'); s.set_defaults(f=cmd_flash_golden)
    s = sp.add_parser('flash-hello', help='SYNC + open on the pedal (read-only)'); s.set_defaults(f=cmd_flash_hello)
    a = ap.parse_args(argv)
    if a.cmd in ('live', 'web'):
        _stop_like_ctrl_c()
    try:
        return a.f(a) or 0
    except (ValueError, KeyError, LookupError, RuntimeError) as ex:
        sys.exit('error: %s' % (ex.args[0] if ex.args else ex))


if __name__ == '__main__':
    sys.exit(main())
