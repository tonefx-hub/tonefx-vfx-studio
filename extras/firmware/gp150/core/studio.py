"""The Valeton GP-150 / GP-180 as fx-studio sees them: the one object a device package hands to the app (`DEVICE`).

fx-studio (backend/fxstudio) never imports the rest of this package: it asks `DEVICE`. A new pedal plugs in
by providing a package with a `studio.py` that exposes the same attributes and methods and by being listed in
backend/fxstudio/devices.py. This module must not import fxstudio (the dependency goes one way).

What the app expects of a device:

  constants   id, name, MENUS, BLOCKED, LIMITS, MAX_COST, MAX_PARAMS, RATE, BLOCK, FORMATS, sdk_dir
  images      open_image(blob) -> Image            raises ValueError with a readable message
              Image: info, slots(), slot(menu), default_category(menu), new_id(menu, taken, seed),
              factory_ids(),
                     effect_names(), problems()
  SDK         sdk_files() -> {name: text}, sdk_symbols() -> [..editor completion..]
  jobs        build(fw_path, manifest_path, outdir) -> report         (own process, see fxstudio.buildjob)
              open_module(fw_path, manifest_path, elf) -> Module      (set_knob, init, process_raw)
              export(fw_path, out_path, spec) -> report
  flashing    pedal_status(), flash_ready(), flash(image_path, trace_path, emit), FlashFail
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
from collections import Counter
from pathlib import Path

from . import sdk, targets
from .library import MENUS as _MENUS, UnsupportedEntry, menu_index
from .project import GP150

# images whose layout these tools were verified against (on the pedal)
VERIFIED = {
    '6f1d4357086aa869c4856afa0279feb892ff72124a094d7d40a417fe641236d3': 'GP-150 V1.1.1',
}

# images checked on the binaries only (never on a pedal): the library, the 12 windows and the loader / trampolines
# are the GP-150's (see project.py), the container rebuilds byte for byte. The text is shown to the user.
BINARY_CHECKED = {
    'e6512040f1a3b7c61a9bbdb32e39adc0dd504c0ea8804ad145a775304653060a': 'GP-180 V1.1.1',
}
NOTES_BY_MODEL = {
    'GP-180': 'GP-180: a biblioteca de efeitos, as janelas de memória e o loader são os mesmos da GP-150 (conferido '
              'nos binários); o firmware gerado ainda não foi testado no pedal. Gravação pelo Valeton Suite.',
}

BLOCKED = {
    'NS': 'engine de captura (ClONE/NAM): recebe dados no Init, efeitos em C não entram aqui',
    'CAB': 'engine de IR: recebe o banco de gabinetes no Init',
    'VOL': 'volume de saída: janela de 512 B, sem RAM',
}

NOTES = {
    'WAH': 'sem SDRAM: nada de delay lines grandes',
    'EQ': 'só 1 KB de OCRAM e sem SDRAM: filtros simples',
    'DST': 'só 3 KB de OCRAM',
    'AMP': 'só 2 KB de OCRAM; efeitos do AMP escolhem um gabinete padrão (link_id)',
    'DLY': 'SDRAM de 4 MB (buffers longos), mas só 3 KB de OCRAM',
    'RVB': 'SDRAM de 600 KB, só 1 KB de OCRAM',
    'MOD': 'janela mais folgada para efeitos médios',
    'PRE': 'janela folgada; boa para pitch/comp/boost',
}

# display formats (param f3) offered to effect authors; docs/formato.md. The pedal draws a value from f3 ALONE
# (min/max/step do not change it), so decimals/unit say what the screen shows: measured on the V1.1.1 formatters.
def _fmt(f3, label, example, decimals=0, unit='', **extra):
    return dict(f3=f3, label=label, example=example, decimals=decimals, unit=unit, **extra)


FORMATS = [
    _fmt(21, 'inteiro, sem unidade', 'Mix, Level 0..100'),
    _fmt(138, '1 casa decimal', 'Ratio 0,5..4', 1),
    _fmt(71, '2 casas decimais', 'Q 0,10..10', 2),
    _fmt(0, 'chave Off/On', 'Sync, Trail'),
    _fmt(34, 'Hz com 2 casas', 'Rate 0,10..10 Hz', 2, 'Hz'),
    _fmt(35, 'Hz inteiro', 'Freq 50..900 Hz', 0, 'Hz'),
    _fmt(106, 'Hz, kHz a partir de 1000', 'Tone 200..8000 Hz', 0, 'Hz', khz=True),
    _fmt(22, 'low cut em Hz (Off abaixo de 20)', 'Low Cut 19..2000', 0, 'Hz', offBelow=20),
    _fmt(23, 'high cut em Hz (Off acima de 20000)', 'High Cut 2000..20001', 0, 'Hz', offAbove=20000),
    _fmt(25, 'ms inteiro', 'Time 20..4000 ms', 0, 'ms'),
    _fmt(63, 'ms com 1 casa', 'Attack 0,1..100 ms', 1, 'ms'),
    _fmt(115, 'pre-delay em ms', 'Pre Delay 0..100', 0, 'ms'),
    _fmt(183, 'segundos com 2 casas', 'Decay 0,10..10 s', 2, 's'),
    _fmt(39, 'dB inteiro', 'Gain -12..12 dB', 0, 'dB'),
    _fmt(57, 'dB com 1 casa', 'Level -20..4 dB', 1, 'dB'),
    _fmt(163, '% inteiro', 'Depth 0..100 %', 0, '%'),
    _fmt(30, '% com 1 casa', 'Time R% 1..100', 1, '%'),
    _fmt(29, 'bipolar -100..100', 'Feedback, Spread'),
    _fmt(93, 'banda de EQ -50..50', 'Gain'),
]

# effect ids (FXID): the pedal and the presets tell effects apart by (slot, id). Ours have the slot's type byte and a low part in
# NEW_ID_LOW, far above the factory ones; the type bytes of RESERVED_PREFIXES belong to the IR and capture engines
NEW_ID_LOW = (0x800000, 0xFFFFFF)
RESERVED_PREFIXES = (0x0A, 0x0F)

NO_RAM = ('NS', 'AMP', 'CAB', 'VOL')      # engines that load their model/IR from the app: nothing to measure


def opts_of(m, idx):
    """select parameters keep their labels in the manifest only (the pedal stores just the index)"""
    for i, q in enumerate(m['params']):
        if int(q.get('idx', i)) == idx and q.get('options'):
            return {'options': list(q['options'])}
    return {}


class Image:
    """one parsed firmware image and what the app asks about it"""

    def __init__(self, blob):
        try:
            self.gp = GP150(blob)
        except UnsupportedEntry as e:
            raise ValueError('este firmware tem efeitos num formato que o fx-studio não usa (firmware modificado por '
                             'outra ferramenta?): envie o original da Valeton ou um gerado pelo fx-studio') from e
        except ValueError:
            raise
        except Exception as e:                      # truncated/garbage files fail deep inside the parser
            raise ValueError('não é um firmware GP-150/GP-180 legível (%s: %s)' % (type(e).__name__, e)) from e
        gp = self.gp
        sha = hashlib.sha256(blob).hexdigest()
        used = len(gp.library.original)
        self.sha256 = sha
        self.info = {
            'model': gp.fw.model,
            'version': gp.fw.version,
            'app_version': gp.app.version,
            'size': len(blob),
            'sha256': sha,
            'verified': sha in VERIFIED,
            'verified_as': VERIFIED.get(sha),
            'checked_as': BINARY_CHECKED.get(sha),           # compatible by the binaries, not tested on a pedal
            'note': NOTES_BY_MODEL.get(gp.model, ''),
            'native_flash': gp.model == 'GP-150',
            'library': {'used': used, 'room': gp.flash_room, 'ram_limit': 0x200000,
                        'free': min(gp.flash_room, 0x200000) - used,
                        'effects': sum(len(r) for r in gp.library.menus)},
        }
        self._ram, self._cats = {}, {}

    def slots(self):
        gp = self.gp
        out = []
        for w in gp.windows:
            name = _MENUS[w.menu]
            row = gp.library.menus[w.menu]
            out.append({
                'index': w.menu,
                'menu': name,
                'blocked': name in BLOCKED,
                'note': BLOCKED.get(name) or NOTES.get(name, ''),
                'window': {
                    'code': {'addr': w.code, 'size': w.code_cap},
                    'ocram': {'addr': w.iram, 'size': w.iram_size},
                    'sdram': {'addr': w.sram, 'size': w.sram_size},
                },
                'effects': len(row),
                'largest_code': max((len(e.code) for e in row), default=0),
                'cost': {'min': min((e.cost for e in row), default=0),
                         'max': max((e.cost for e in row), default=0)},
            })
        return out

    def factory_ram(self, menu, index):
        """{entry id: (ocram, sdram)} bytes the factory effects touch after Init + a few blocks, measured in the
        emulator (the same method the build check uses on our modules); {} for the engine slots"""
        if menu in NO_RAM:
            return {}
        if menu not in self._ram:
            from . import emu
            w = self.gp.windows[index]
            out = {}
            for e in self.gp.library.menus[index]:
                try:
                    m = emu.ModuleEmu(e, w, self.gp.app, measure=True)
                    m.init()
                    for _ in range(8):
                        m.process([0.1] * 64)
                    out[e.id] = m.ram_used()
                except Exception:                   # not measurable: show nothing rather than a wrong number
                    pass
            self._ram[menu] = out
        return self._ram[menu]

    def slot(self, menu):
        for s in self.slots():
            if s['menu'] == menu.upper():
                ram = self.factory_ram(s['menu'], s['index'])
                s['list'] = [{'id': '%#010x' % e.id, 'name': e.name, 'category': e.category, 'cost': e.cost,
                              'code': len(e.code), 'const': len(e.const), 'params': [p.name for p in e.params],
                              'ocram': ram[e.id][0] if e.id in ram else None,
                              'sdram': ram[e.id][1] if e.id in ram else None}
                             for e in self.gp.library.menus[s['index']] if e.name != 'None']
                return s
        raise KeyError(menu)

    def default_category(self, menu):
        """the category the pedal shows for our effects in `menu`: the one most factory effects there use (the
        user never sets it: it only groups effects in the pedal's own list)"""
        key = menu.upper()
        if key not in self._cats:
            row = self.gp.library.menus[_MENUS.index(key)]
            c = Counter(e.category for e in row if e.name != 'None' and e.category)
            self._cats[key] = c.most_common(1)[0][0][:LIMITS['category']] if c else 'Custom'
        return self._cats[key]

    def new_id(self, menu, taken=(), seed=None):
        """an effect id for `menu`: the menu's usual type byte, then a number of NEW_ID_LOW, clear of the factory ids in
        that menu and of `taken`. Drawn at random, so that two authors do not get the same one; with `seed` (bytes) it
        is derived from them instead: the same seed gives the same id in any account"""
        name = menu.upper()
        k = _MENUS.index(name)
        row = self.gp.library.menus[k]
        prefix = Counter(e.id >> 24 for e in row).most_common(1)[0][0] if row else k
        if prefix in RESERVED_PREFIXES:
            raise ValueError('o slot %s não recebe ids novos (tipo %#04x reservado)' % (name, prefix))
        used = {e.id for e in row} | set(taken)
        low, high = NEW_ID_LOW
        for n in range(1000):
            if seed is None:
                r = secrets.randbelow(high - low + 1)
            else:
                digest = hashlib.sha256(b'fxid\0%s\0%d\0' % (name.encode(), n) + seed).digest()
                r = int.from_bytes(digest[:8], 'big') % (high - low + 1)
            i = prefix << 24 | (low + r)
            if i not in used:
                return i
        raise RuntimeError('no free id in %s' % menu)

    def factory_ids(self):
        """{menu: set of the effect ids this image carries}"""
        return {_MENUS[k]: {e.id for e in row} for k, row in enumerate(self.gp.library.menus)}

    def inspect_binary(self, menu, raw):
        """a pre-linked effect entry (what a binary package carries) for the slot `menu` of THIS firmware: parsed, and
        checked against what the pedal's loader needs. -> (info dict, [problems]); raises ValueError when `raw` is not
        an effect entry at all. The emulator run (sdk.check) happens at export, in the sandboxed job."""
        from . import library
        e = library.Entry(raw)
        k = _MENUS.index(menu.upper())
        w = self.gp.window(k)
        bad = []
        if not e.entry_points_in(w.code):
            bad.append('Init/Process fora do código: o módulo não foi linkado para a janela de código do slot %s (%#x)'
                       % (_MENUS[k], w.code))
        if len(e.code) > w.code_cap:
            bad.append('código de %d bytes: o slot %s cabe %d' % (len(e.code), _MENUS[k], w.code_cap))
        if len(e.const) > w.sram_size:
            bad.append('constantes de %d bytes: o slot %s tem %d de SDRAM' % (len(e.const), _MENUS[k], w.sram_size))
        elif e.const and not (w.sram <= e.srom and e.srom + len(e.const) <= w.sram + w.sram_size):
            bad.append('as constantes precisam ficar dentro da janela de SDRAM do slot (%#x, %d bytes), estão em %#x'
                       % (w.sram, w.sram_size, e.srom))
        if not 1 <= e.cost <= Gp150.MAX_COST:
            bad.append('custo %d: precisa ir de 1 a %d' % (e.cost, Gp150.MAX_COST))
        if len(e.params) > sdk.MAX_PARAMS:
            bad.append('%d parâmetros: o slot aceita %d' % (len(e.params), sdk.MAX_PARAMS))
        return {'name': e.name, 'category': e.category, 'id': e.id, 'cost': e.cost,
                'params': [p.as_dict() for p in e.params]}, bad

    def effect_names(self):
        return [e.name for row in self.gp.library.menus for e in row]

    def problems(self):
        """errors the pedal's loader would reject this image for (empty = fine)"""
        return self.gp.validate()[0]


class Module:
    """a built effect running in the emulator, for the offline render"""

    def __init__(self, fw_path, manifest_path, elf):
        gp = GP150.open(fw_path)
        m = sdk.load_manifest(manifest_path)
        w = gp.window(menu_index(m['menu']))
        self.entry, _ = sdk.entry_from_elf(m, w, elf)
        from . import emu
        self.me = emu.ModuleEmu(self.entry, w, gp.app, measure=False)   # passed the budgeted check at build time

    def set_knob(self, name, value):
        """clamp and apply; (canonical name, applied value), or None when there is no such knob"""
        p = next((p for p in self.entry.params if p.name.lower() == name.lower()), None)
        if p is None:
            return None
        v = min(max(float(value), p.min), p.max)
        self.me.set(p.name, v)
        return p.name, v

    def init(self):
        self.me.init()

    def process_raw(self, raw):
        return self.me.process_raw(raw)


class FlashFail(Exception):
    def __init__(self, step, msg):
        super().__init__(msg)
        self.step, self.msg = step, msg


def _native_flash_model(fw):
    """the bootloader protocol (USB ids, golden capture) is the GP-150's; another model goes through the Suite"""
    if fw.model != 'GP-150':
        raise FlashFail('image', 'a gravação direta só foi verificada na GP-150; esta imagem é da %s. Grave pelo '
                                 'Valeton Suite.' % fw.model)


class Gp150:
    id = 'gp150'                      # the registry key and the stored-data key: kept from when it was the GP-150 only
    name = 'Valeton GP-150 / GP-180'
    TARGET = 'gp150'                  # the binary target its builds are for (devices/targets.json)
    MENUS = list(_MENUS)
    BLOCKED = BLOCKED
    FORMATS = FORMATS
    LIMITS = {'effect': 15, 'category': 11, 'param': 11}
    MAX_COST = 100
    MAX_PARAMS = 15
    RATE = 48000
    BLOCK = 64
    sdk_dir = Path(__file__).resolve().parents[1] / 'sdk'
    FlashFail = FlashFail

    # ---- firmware images -------------------------------------------------------------------------
    def open_image(self, blob):
        return Image(blob)

    # ---- SDK, for the editor and the AI -------------------------------------------------------------
    def sdk_files(self):
        """the SDK header (and runtime) the effect is compiled against"""
        return {f.name: f.read_text(encoding='utf-8') for f in sorted(self.sdk_dir.glob('*.[ch]'))}

    def sdk_symbols(self):
        """helpers and macros from vfx1_module.h, for editor completion"""
        text = self.sdk_files().get('vfx1_module.h', '')
        out = []
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            m = re.match(r'static inline (\w[\w ]*?\*?)\s*(gp_\w+)\s*\(([^)]*)\)', ln)
            if m:
                doc = lines[i - 1].strip() if i and lines[i - 1].strip().startswith('/*') else ''
                out.append({'name': m[2], 'kind': 'function',
                            'signature': '%s %s(%s)' % (m[1].strip(), m[2], m[3]),
                            'params': [a.strip().split()[-1].lstrip('*') for a in m[3].split(',') if a.strip()],
                            'doc': doc.strip('/* ').strip()})
            m = re.match(r'#define\s+(VFX1_(?!MODULE_H)\w+)(\([^)]*\))?\s+(.*)', ln)
            if m and not m[2]:
                out.append({'name': m[1], 'kind': 'macro', 'signature': '%s %s' % (m[1], m[3].strip()),
                            'params': [], 'doc': ''})
        return out

    # ---- jobs (run in a child process of the app) ----------------------------------------------------
    def build(self, fw_path, manifest_path, outdir):
        """compile + link + check + cost one effect; a JSON-able report (stage says where it stopped)"""
        t0 = time.time()
        srcdir = os.path.dirname(os.path.abspath(manifest_path))
        rep = {'ok': False, 'stage': 'manifest', 'errors': [], 'warnings': [], 'diagnostics': [], 'notes': []}

        def fail(stage, msg, text=''):
            rep.update(stage=stage)
            rep['errors'].append(_clean(msg, srcdir, outdir))
            if text:
                rep['diagnostics'] += diagnostics(text, srcdir)
                rep['log'] = _clean(text, srcdir, outdir)
            rep['seconds'] = round(time.time() - t0, 2)
            return rep

        gp = GP150.open(fw_path)
        m = sdk.load_manifest(manifest_path)
        try:
            menu = menu_index(m['menu'])
        except Exception as e:
            return fail('manifest', str(e))
        w = gp.window(menu)
        rep['menu'] = _MENUS[menu]

        problems = []
        for srcname in m['sources']:
            try:
                with open(os.path.join(m['_dir'], srcname), encoding='utf-8', errors='replace') as f:
                    problems += check_source(f.read())
            except OSError as ex:
                return fail('manifest', 'não consegui ler %s: %s' % (srcname, ex.strerror))
        if problems:
            rep['errors'] += problems[1:]
            return fail('compile', problems[0])

        warnings = []
        try:
            rep['stage'] = 'compile'
            elf = sdk.compile_link(m, w, outdir, log=warnings.append)
        except RuntimeError as e:
            msg = str(e)
            stage = 'link' if msg.startswith('link failed') else 'compile'
            head, _, text = msg.partition('\n')
            if stage == 'link':
                nice = link_errors(text, _MENUS[menu])
                if nice:
                    rep['errors'] += nice[1:]
                    return fail(stage, nice[0], text)
                head = 'falha no link para o slot %s' % _MENUS[menu]
            else:
                head = 'falha na compilação'
            return fail(stage, head, text)
        except ValueError as e:
            return fail('compile', str(e))
        for t in warnings:
            rep['diagnostics'] += diagnostics(t, srcdir)
            rep['warnings'].append(_clean(t, srcdir, outdir))

        try:
            rep['stage'] = 'module'
            e, usage = sdk.entry_from_elf(m, w, elf)
        except ValueError as ex:
            return fail('module', str(ex))
        rep['usage'] = usage

        rep['stage'] = 'check'
        err, notes = sdk.check(e, w, gp.app)
        rep['notes'] = notes
        if err:
            rep['errors'] += err
            rep['seconds'] = round(time.time() - t0, 2)
            return rep

        rep['stage'] = 'cost'
        instr, est = sdk.estimate_cost(e, w, gp.app)
        declared = str(m.get('cost', 'auto'))
        e.cost = est if declared == 'auto' else int(declared)
        rep.update(instr_per_block=round(instr), cost=e.cost, cost_estimate=est, cost_auto=declared == 'auto')
        if e.cost < est:
            rep['warnings'].append('custo declarado %d abaixo da estimativa %d: o pedal pode aceitar presets que o '
                                   'sobrecarregam' % (e.cost, est))
        rep.update(ok=True, stage='done', id='%#010x' % e.id, name=e.name, seconds=round(time.time() - t0, 2))
        return rep

    def open_module(self, fw_path, manifest_path, elf):
        return Module(fw_path, manifest_path, elf)

    def _effect(self, gp, item):
        """an export item's build as a library entry, with its declared cost -> (manifest, menu, entry, usage, errors)"""
        from . import library
        bdir = item['dir']
        m = sdk.load_manifest(os.path.join(bdir, 'manifest.json'))
        menu = menu_index(m['menu'])
        w = gp.window(menu)
        if os.path.isfile(os.path.join(bdir, 'entry.bin')):       # a binary package's effect: already linked
            with open(os.path.join(bdir, 'entry.bin'), 'rb') as f:
                e = library.Entry(f.read())
            e.id = int(str(m['id']), 0)
            err, _ = sdk.check(e, w, gp.app)
            if err:
                return m, menu, e, None, err
            usage = dict(code=len(e.code), code_cap=w.code_cap, const=len(e.const), sdram=len(e.const),
                         sdram_cap=w.sram_size, ocram=0, ocram_cap=w.iram_size)
        else:
            e, usage = sdk.entry_from_elf(m, w, os.path.join(bdir, 'module.elf'))
        e.cost = int(item['cost'])
        return m, menu, e, usage, []

    def _export_vfx(self, gp, out_path, spec):
        """spec items marked "vfx": instead of an image, `out_path` gets a JSON with one .vfx file (base64) per effect,
        for the pedal's slots (fw_vfx/docs/vfx.md). One effect that cannot be one does not stop the others."""
        t = targets.TARGETS.get((gp.model, gp.fw.version))
        if not (t and t.vfx_on_device):                   # mapped is not enough: a model is offered once proven on the pedal
            proven = ', '.join('%s %s' % (x.model, x.version) for x in targets.TARGETS.values() if x.vfx_on_device)
            return {'ok': False, 'errors': ['VFX no fx-studio só existe para a %s; o firmware carregado é %s %s%s' % (
                proven, gp.model, gp.fw.version,
                ' (suporte ainda não verificado no equipamento)' if t else '')]}
        from fw_vfx import listext
        out = []
        for item in spec:
            r = {'project': item.get('pid'), 'title': item['title'], 'ok': False}
            out.append(r)
            try:
                _, menu, e, _, err = self._effect(gp, item)
                if err:
                    r['error'] = '; '.join(err)
                    continue
                if menu not in listext.BLOCKS:
                    r['error'] = 'o slot %s não recebe efeitos VFX' % _MENUS[menu]
                    continue
                if not e.name.startswith('@'):                 # the mark that tells a guest apart in the pedal's list
                    e.name = ('@' + e.name)[:LIMITS['effect']]
                    e.raw = None
                m = sdk.load_manifest(os.path.join(item['dir'], 'manifest.json'))
                options = {p.idx: opts_of(m, p.idx).get('options') for p in e.params}
                doc = listext.vfx_file(listext.container(e.pack(), menu), m.get('description'), options)
                data = json.dumps(doc, ensure_ascii=False).encode('utf-8')
                r.update(ok=True, menu=_MENUS[menu], name=e.name, cost=e.cost, id='%#010x' % e.id,
                         data=base64.b64encode(data).decode())
            except Exception as ex:
                r['error'] = str(ex)
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump({'effects': out}, f)
        return {'ok': True}

    def export(self, fw_path, out_path, spec):
        """spec: [{"dir": build dir (module.elf + manifest.json), "cost": n, "title": ..., "pid": ...}]. The
        factory library gets those effects added (end of their slot's list) and the image is built with the
        checks the pedal's loader relies on. A JSON-able report."""
        from . import library
        gp = GP150.open(fw_path)
        if spec and all(i.get('vfx') for i in spec):
            return self._export_vfx(gp, out_path, spec)
        lib = library.clone(gp.library)
        added, errors = [], []
        for item in spec:
            try:
                m, menu, e, usage, err = self._effect(gp, item)
                if err:
                    errors.append('%s: %s' % (item['title'], '; '.join(err)))
                    continue
                if any(x.id == e.id for x in lib.menus[menu]):
                    errors.append('%s: o id %#x já existe no slot %s (outro efeito seu ou de fábrica)' % (
                        item['title'], e.id, _MENUS[menu]))
                    continue
                lib.add(menu, e)
                added.append({'project': item.get('pid'), 'menu': _MENUS[menu], 'name': e.name,
                              'id': '%#010x' % e.id, 'cost': e.cost, 'usage': usage,
                              'params': [dict(p.as_dict(), **opts_of(m, p.idx)) for p in e.params]})
            except Exception as ex:                   # one bad project must not hide the others' problems
                errors.append('%s: %s: %s' % (item['title'], type(ex).__name__, ex))
        if errors:
            return {'ok': False, 'errors': errors}
        err, warn = gp.validate(lib)
        if err:
            return {'ok': False, 'errors': err, 'warnings': warn}
        data, warn = gp.build(lib)
        with open(out_path, 'wb') as f:
            f.write(data)
        size = len(lib.pack())
        return {'ok': True, 'effects': added, 'warnings': warn, 'diff': library.diff(gp.library, lib),
                'library': {'bytes': size, 'before': len(gp.library.pack()), 'flash_room': gp.flash_room,
                            'ram_copy': library.LIB_RAM_BUFFER},
                'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

    # ---- flashing the pedal ---------------------------------------------------------------------------
    def pedal_status(self):
        from . import flash
        usb = flash.pedal_usb()
        dev = flash.pedal_rawmidi()
        return {'usb': {flash.PID_NORMAL: 'normal', flash.PID_BOOT: 'update'}.get(usb), 'device': dev,
                'access': bool(dev and os.access(dev, os.R_OK | os.W_OK))}

    def flash_ready(self):
        """the reference files of the frame generator's golden test exist (the update refuses to run without)"""
        from . import __main__ as cli
        return os.path.exists(cli.FLASH_REF_CAPTURE) and os.path.exists(cli.FLASH_REF_BIN)

    _golden_ok = {}

    def flash_plan(self, image):
        """what a browser needs to write `image` over Web MIDI: the same checks as `flash` (valid image, CRCs, golden
        test of the frame generator), then the messages. -> (meta dict, [(kind, label, payload), ...])
        kind: open | start | block | end | finish; `enter` (the message that reboots the pedal into the bootloader) is
        in meta. The browser only frames, sends and waits for answers: it builds nothing of the update itself."""
        from . import __main__ as cli
        from . import flash, htfw
        try:
            blob = open(image, 'rb').read()
            fw = htfw.Firmware(blob)
            _native_flash_model(fw)
            flash.check_image(fw)
        except FlashFail:
            raise
        except Exception as e:
            raise FlashFail('image', 'o arquivo não é uma imagem válida: %s' % e)
        for p in (cli.FLASH_REF_CAPTURE, cli.FLASH_REF_BIN):
            if not os.path.exists(p):
                raise FlashFail('golden', 'falta o arquivo de referência do teste: %s (a atualização só roda onde '
                                          'ele existe)' % p)
        key = (cli.FLASH_REF_CAPTURE, os.path.getmtime(cli.FLASH_REF_CAPTURE), os.path.getmtime(cli.FLASH_REF_BIN))
        if key not in self._golden_ok:
            ok, det = flash.golden(cli.FLASH_REF_CAPTURE, htfw.Firmware(open(cli.FLASH_REF_BIN, 'rb').read()))
            if not ok:
                raise FlashFail('golden', 'o teste de referência FALHOU, nada foi enviado ao pedal: %s' % det)
            self._golden_ok[key] = det
        msgs = []
        for label, payload in flash.plan(fw):
            kind = label.split()[0]
            msgs.append((kind, label, payload))
        total = sum((s.len + flash.BLOCK - 1) // flash.BLOCK for s in fw.sections)
        meta = {'model': fw.model, 'version': fw.version, 'blocks': total, 'golden': self._golden_ok[key],
                'enter': flash.msg_enter_update(blob).hex(), 'sections': [s.tag for s in fw.sections]}
        return meta, msgs

    def flash(self, image, trace_path, emit):
        """the whole update, with the same checks as `flash` on the command line. `emit(event dict)` gets steps,
        progress and log lines; raises FlashFail(step, msg). The bootloader is never written, so any failure
        leaves a pedal that comes back in update mode after a power cycle."""
        from . import __main__ as cli
        from . import flash, htfw

        def step(id, state, msg=''):
            emit({'t': 'step', 'id': id, 'state': state, 'msg': msg})

        step('image', 'run', 'conferindo o arquivo')
        try:
            blob = open(image, 'rb').read()
            fw = htfw.Firmware(blob)
            _native_flash_model(fw)
            flash.check_image(fw)
        except FlashFail:
            raise
        except Exception as e:
            raise FlashFail('image', 'o arquivo não é uma imagem válida: %s' % e)
        total = sum((s.len + flash.BLOCK - 1) // flash.BLOCK for s in fw.sections)
        step('image', 'ok', '%s %s, %d blocos de 4 KB, CRCs ok' % (fw.model, fw.version, total))

        step('golden', 'run', 'testando o gerador de frames contra a captura de referência')
        for p in (cli.FLASH_REF_CAPTURE, cli.FLASH_REF_BIN):
            if not os.path.exists(p):
                raise FlashFail('golden', 'falta o arquivo de referência do teste: %s (a atualização só roda onde '
                                          'ele existe)' % p)
        ok, det = flash.golden(cli.FLASH_REF_CAPTURE, htfw.Firmware(open(cli.FLASH_REF_BIN, 'rb').read()))
        if not ok:
            raise FlashFail('golden', 'o teste de referência FALHOU, nada foi enviado ao pedal: %s' % det)
        step('golden', 'ok', det)

        step('pedal', 'run', 'procurando o pedal')
        mode = flash.pedal_usb()
        if mode not in (flash.PID_NORMAL, flash.PID_BOOT):
            raise FlashFail('pedal', 'pedal não encontrado no USB (ligado e com o cabo USB?)')
        try:
            dev = flash.open_device()
        except flash.DeviceError as e:
            raise FlashFail('pedal', str(e))
        step('pedal', 'ok', 'pedal em modo %s (%s)' % ('normal' if mode == flash.PID_NORMAL else 'atualização', dev))

        with open(trace_path, 'w') as t:
            if mode == flash.PID_NORMAL:
                step('enter', 'run', 'pedindo ao pedal para entrar em modo de atualização')
                try:
                    if not flash.enter_update(blob, dev, trace=t):
                        raise FlashFail('enter', 'o pedal não voltou em modo de atualização (84ef:0187) em 20 s')
                    dev = flash.open_device()
                except (flash.DeviceError, TimeoutError, OSError) as e:
                    raise FlashFail('enter', str(e))
                time.sleep(2.0)
                step('enter', 'ok', 'pedal em modo de atualização')

            step('write', 'run', 'gravando')
            last = [0.0]

            def progress(done, total, tag, elapsed):
                now = time.monotonic()
                if now - last[0] < 0.5 and done != total:
                    return
                last[0] = now
                eta = elapsed / done * (total - done) if done and tag != 'BT/PD' else 0
                emit({'t': 'progress', 'tag': tag, 'done': done, 'total': total, 'eta': round(eta)})

            try:
                flash.flash(fw, dev, log=lambda s: emit({'t': 'log', 'msg': s.strip()}), trace=t, progress=progress)
            except Exception as e:
                raise FlashFail('write', 'falhou: %s' % e)
        step('write', 'ok', 'todas as seções foram enviadas')

        step('reboot', 'run', 'o pedal está gravando o Bluetooth/PD e vai reiniciar (cerca de 1 minuto)')
        for _ in range(120):
            if flash.pedal_usb() == flash.PID_NORMAL:
                step('reboot', 'ok', 'o pedal voltou em modo normal')
                return True
            time.sleep(1)
        raise FlashFail('reboot', 'o pedal não voltou em modo normal em 2 minutos (USB: %s)' % flash.pedal_usb())


LIMITS = Gp150.LIMITS

# ---- what the C source may do ------------------------------------------------------------------------
# An effect is pure DSP: no files, no assembly, no reading other files into the binary. The compiler runs on the
# server, so `#include "/path"` or `#embed` would read the server's files (and print them in the error). The real
# boundary is the sandbox the build runs in (jobs.py, sandbox.py); this check is the readable message and a second
# layer where there is no sandbox. Best effort by nature: macros can build tokens.
ALLOWED_QUOTED = {'vfx1_module.h', 'gp150_module.h'}       # the second: its former name
ALLOWED_ANGLE = {'stdint.h', 'stddef.h', 'stdbool.h', 'float.h', 'limits.h', 'stdalign.h', 'stdnoreturn.h',
                 'iso646.h', 'stdarg.h'}
_DIRECTIVE = re.compile(r'^\s*(?:#|%:)\s*([A-Za-z_]\w*)\s*(.*?)\s*$')
_FORBIDDEN_TOKENS = re.compile(r'\b(asm|__asm__|__asm|__has_include|__has_include_next|__has_embed)\b')


def _scan(text):
    """-> (lines with comments removed and strings kept, lines with comments removed and string contents blanked).
    Line splices and trigraph backslashes are joined first, the way the preprocessor does, so `#inc\\<nl>lude` is seen."""
    t = text.replace('??/\r\n', '\\\n').replace('??/\n', '\\\n')
    t = re.sub(r'\\\r?\n', '', t)
    keep, blank, i, n = [], [], 0, len(t)
    while i < n:
        c = t[i]
        if t.startswith('//', i):
            j = t.find('\n', i)
            i = n if j < 0 else j
        elif t.startswith('/*', i):
            j = t.find('*/', i + 2)
            seg = t[i:n if j < 0 else j + 2]
            keep.append(' ' + '\n' * seg.count('\n'))
            blank.append(' ' + '\n' * seg.count('\n'))
            i = n if j < 0 else j + 2
        elif c in '"\'':
            j = i + 1
            while j < n and t[j] != c and t[j] != '\n':
                j += 2 if t[j] == '\\' else 1
            keep.append(t[i:j + 1])
            blank.append(c + c)
            i = j + 1
        else:
            keep.append(c)
            blank.append(c)
            i += 1
    return ''.join(keep).split('\n'), ''.join(blank).split('\n')


def check_source(text):
    """messages (Portuguese, for the user) for what an effect's source may not contain; [] when it is fine"""
    out = []
    keep, blank = _scan(text)
    for no, line in enumerate(keep, 1):
        m = _DIRECTIVE.match(line)
        if not m:
            continue
        name, rest = m.groups()
        if name in ('include', 'include_next', 'import'):
            q = re.fullmatch(r'"([^"]*)"', rest)
            a = re.fullmatch(r'<([^>]*)>', rest)
            if name == 'include' and ((q and q[1] in ALLOWED_QUOTED) or (a and a[1] in ALLOWED_ANGLE)):
                continue
            out.append('linha %d: #%s %s não é permitido: um efeito só inclui "vfx1_module.h" e cabeçalhos '
                       'freestanding (%s)' % (no, name, rest[:60], ', '.join(sorted(ALLOWED_ANGLE))))
        elif name == 'embed':
            out.append('linha %d: #embed não é permitido (um efeito não lê arquivos)' % no)
    for no, line in enumerate(blank, 1):
        m = _FORBIDDEN_TOKENS.search(line)
        if m:
            out.append('linha %d: "%s" não é permitido (sem assembly inline nem sondagem de arquivos)' % (no, m[1]))
    return out


# ---- build diagnostics, in the user's words ---------------------------------------------------------
DIAG = re.compile(r'^(?P<file>[^:\n]+):(?P<line>\d+):(?P<col>\d+): (?P<sev>error|warning|note): (?P<msg>.*)$')
REGION = {'ITCM': ('código', 'deixe o código menor ou use "Constantes em: SDRAM"'),
          'OCRAM': ('estado (variáveis estáticas)', 'use menos estado, ou mova buffers para VFX1_SRAM'),
          'SDRAM': ('buffers VFX1_SRAM + constantes', 'use buffers menores, ou escolha um slot com mais SDRAM')}
OVERFLOW = re.compile(r"section '([^']+)' will not fit in region '(\w+)': overflowed by (\d+) bytes")


def diagnostics(text, srcdir):
    out = []
    for ln in text.splitlines():
        m = DIAG.match(ln.strip())
        if m:
            f = m['file']
            out.append({'file': os.path.relpath(f, srcdir) if os.path.isabs(f) else f,
                        'line': int(m['line']), 'col': int(m['col']), 'severity': m['sev'], 'message': m['msg']})
    return out


def link_errors(text, menu):
    """lld's overflow lines, in the user's words"""
    out = []
    for sec, region, n in OVERFLOW.findall(text):
        what, hint = REGION.get(region, (region, ''))
        out.append('não cabe na janela do %s: %s passa %s bytes do limite (%s). Dica: %s.'
                   % (menu, what, '{:,}'.format(int(n)).replace(',', '.'), region, hint))
    return out


def _clean(text, srcdir, outdir):
    """paths inside the container mean nothing to the user"""
    return text.replace(srcdir + os.sep, '').replace(outdir + os.sep, '')


DEVICE = Gp150()
