"""Library edits described in JSON, applied to a copy of the factory library.

{
  "description": "free text",
  "ops": [
    {"op": "rename",  "menu": "DLY", "effect": "Pure", "to": "Pure Echo"},
    {"op": "set",     "menu": "AMP", "effect": "Tweedy", "category": "Clean", "cost": 10},
    {"op": "param",   "menu": "DLY", "effect": "Pure", "param": "Mix",
                      "name": "Wet", "default": 30, "min": 0, "max": 100, "step": 1},
    {"op": "move",    "menu": "AMP", "effect": "Dizz VH", "position": 1},
    {"op": "remove",  "menu": "PRE", "effect": "Hammy"},
    {"op": "add",     "manifest": "fx/labtrem/labtrem.json", "position": 1},
    {"op": "add",     "manifest": "fx/labtrem/labtrem.json", "menu": "PRE"},
    {"op": "copy",    "menu": "DLY", "effect": "Tape", "to": "MOD", "name": "Tape M", "position": 1},
    {"op": "port",    "firmware": "QME-200_FW_USB_V1.2.2.bin", "effect": "Harmony D", "menu": "PRE"}
  ]
}

"port" brings an effect from a Matribox II Pro (QME-200) firmware (utils/port_matribox.py): its relocatable module is
linked for the menu's window, the 44.1 kHz constants are moved to 48 kHz, and the cost is estimated in
the emulator. The firmware path is relative to the recipe; nothing of it is copied into this project.

"copy" is the free chain: it re-links a factory module for another slot's memory window
(core.reloc) and adds it to that menu, so any effect can sit in any slot (two delays, a reverb
before the amp...). The copy is checked in the emulator against the original - bit-identical output,
no access to the old window - or refused. It keeps the id, as Valeton does for the effects it ships
in two menus; an id only has to be unique inside its menu.

"free-chain" is the Matribox-style chain (core.chain): every effect is stored once and listed in every
slot but NS and VOL, plus one CAB entry per impulse response; the hooks lay the slots' memory out per preset and
relocate each effect when the pedal loads it, so the effect of any block is chosen on the pedal (two delays, a CAB
before the amp...). {"op": "free-chain"} does all slots; "to": ["MOD", "DST"] limits the slots that receive effects
of other menus; "verify": true measures and checks in the emulator the modules that
fw_free_chain/data/chain-modules.json does not have yet (C effects added by the recipe, another firmware). Put it
after the ops that add effects.

"add" builds a C effect (core.sdk) for the menu its manifest names; the manifest path is relative
to the recipe file.

Ranges: a module was compiled for the range of its factory knobs. Widening min/max can feed it values
it never saw - a delay time past its buffer, a filter past Nyquist - so that is a warning, and the
emulator (`core emu`) is the place to try it before the pedal is.
"""
import json
import os

from .library import MENUS, clone, menu_index

PARAM_KEYS = ('name', 'min', 'max', 'step', 'default', 'idx', 'f1', 'f2', 'f3')


def load(path):
    with open(path, encoding='utf-8') as f:
        r = json.load(f)
    if isinstance(r, list):
        r = {'ops': r}
    r['_dir'] = os.path.dirname(os.path.abspath(path))
    return r


def apply(library, recipe, project=None):
    """returns (new library, log lines, warnings); the input library is not modified.
    `project` (a GP150) is needed for "add", which compiles and checks a C effect."""
    lib = clone(library)
    log, warn = [], []
    for n, op in enumerate(recipe.get('ops', []), 1):
        kind = op.get('op')
        if kind == 'add':
            from . import sdk
            if project is None:
                raise ValueError('op %d (add): needs the firmware project' % n)
            path = os.path.join(recipe.get('_dir', '.'), op['manifest'])
            m, e, rep = sdk.build(path, project, log=log.append, menu=op.get('menu'))
            if any(x.id == e.id for x in lib.menus[m]):
                raise ValueError('op %d (add %s): id %#x is already in menu %s' % (n, e.name, e.id, MENUS[m]))
            lib.add(m, e, op.get('position'))
            u = rep['usage']
            log.append('op %d (add %s/%s): id %s cost %d (~%d instr/block), code %d/%d, OCRAM %d/%d, '
                       'SDRAM %d/%d bytes' % (n, MENUS[m], e.name, rep['id'], e.cost, rep['instr_per_block'],
                                              u['code'], u['code_cap'], u['ocram'], u['ocram_cap'],
                                              u['sdram'], u['sdram_cap']))
            warn += ['op %d (add %s): %s' % (n, e.name, x) for x in rep['notes'] if 'below the estimate' in x]
            continue
        if kind == 'port':
            from utils import port_matribox
            if project is None:
                raise ValueError('op %d (port): needs the firmware project' % n)
            src = os.path.join(recipe.get('_dir', '.'), op['firmware'])
            where = 'op %d (port %s -> %s)' % (n, op.get('effect'), op.get('menu'))
            try:
                with open(src, 'rb') as f:
                    m, e, rep = port_matribox.port(f.read(), op['effect'], project, op['menu'])
            except (OSError, ValueError) as ex:
                raise ValueError('%s: %s' % (where, ex)) from None
            if 'name' in op:
                e.name = op['name']
            if 'cost' in op:
                e.cost = int(op['cost'])
            if any(x.id == e.id for x in lib.menus[m]):
                raise ValueError('%s: id %#x is already in menu %s' % (where, e.id, MENUS[m]))
            lib.add(m, e, op.get('position'))
            u = rep['usage']
            log.append('%s: %r id %s, cost %d (~%d instr/block), code %d/%d, OCRAM %d/%d, SDRAM %d/%d bytes; '
                       '44.1 -> 48 kHz: %s' % (where, e.name, rep['id'], e.cost, rep['instr_per_block'], u['code'],
                                               u['code_cap'], u['ocram'], u['ocram_cap'], u['sdram'], u['sdram_cap'],
                                               '; '.join(rep['retimed']) or 'no constant found'))
            continue
        if kind == 'vfx-slots':                  # v5: guests as entries of the block lists, added at boot (fw_vfx/listext.py, docs/vfx.md)
            lib.vfx_slots = True
            log.append('op %d (vfx-slots): the boot hook on lib_init adds the guests of the NAM / SnapTone slots to the lists' % n)
            continue
        if kind == 'nam-slots':                  # more NAM slots: erases the 20 existing ones on the first boot (docs/mais-slots-nam.md)
            from fw_vfx import namslots
            lib.nam_slots = int(op.get('slots', namslots.SLOTS_MAX))
            log.append('op %d (nam-slots): %d NAM slots; the first boot ERASES the NAM slots the pedal has' % (n, lib.nam_slots))
            continue
        if kind == 'free-chain':
            from fw_free_chain import chain
            if project is None:
                raise ValueError('op %d (free-chain): needs the firmware project' % n)
            menus = [menu_index(x) for x in op['to']] if op.get('to') else None
            if op.get('diag'):                  # memory / flash diagnostic image: fw_free_chain/diag.py, docs/diagnostico-memoria.md
                lib.fc_canary = int.from_bytes(os.urandom(4), 'little')
                lib.fc_diag = 'dump' if op.get('diag') == 'dump' else True
            elif op.get('canary'):              # diagnostic image: see fw_free_chain/chain.py and its docs/cadeia-matribox.md
                lib.fc_canary = int.from_bytes(os.urandom(4), 'little')
            rep = chain.apply(project, lib, to=menus, verify_missing=bool(op.get('verify')), log=lambda s: None)
            log.append('op %d (free-chain): pooled slots %s; added to the lists: %s; memory laid out per preset by '
                       'the hook' % (n, ', '.join(rep['pooled']), ', '.join('%s +%d' % kv for kv in rep['added'].items())))
            for m, why in rep['blocked'].items():
                warn.append('op %d (free-chain): %s keeps its fixed window: %s%s' % (
                    n, m, '; '.join(why[:3]), '...' if len(why) > 3 else ''))
            if rep['full']:
                warn.append('op %d (free-chain): %d entries left out, lists are full (%d max): %s...' % (
                    n, len(rep['full']), chain.MAX_LIST, '; '.join(rep['full'][:3])))
            if rep['unfit']:
                warn.append('op %d (free-chain): bigger than any pool, left out: %s' % (n, ', '.join(rep['unfit'])))
            continue
        if kind == 'copy':
            from . import reloc
            if project is None:
                raise ValueError('op %d (copy): needs the firmware project' % n)
            m, d = menu_index(op['menu']), menu_index(op['to'])
            where = 'op %d (copy %s/%s -> %s)' % (n, MENUS[m], op.get('effect'), MENUS[d])
            if m in reloc.SPECIAL or d in reloc.SPECIAL:
                raise ValueError('%s: %s are special engines, not free-chain slots' % (where, '/'.join(
                    MENUS[x] for x in sorted(reloc.SPECIAL))))
            try:
                src = lib.find(m, op['effect'])
                e, rep = reloc.move(src, project.window(m), project.window(d), project.app,
                                     windows=project.windows)
            except (KeyError, reloc.RelocError) as ex:
                raise ValueError('%s: %s' % (where, ex.args[0] if ex.args else ex)) from None
            if 'name' in op:
                e.name = op['name']
            if d != menu_index('AMP') and e.link_id != -1:
                e.link_id = -1                # the default-cabinet link only means something in the AMP slot,
                                              # and Valeton's own cross-menu copies all carry -1
            if any(x.id == e.id for x in lib.menus[d]):
                raise ValueError('%s: id %#x is already in menu %s' % (where, e.id, MENUS[d]))
            lib.add(d, e, op.get('position'))
            nd = rep['need']
            log.append('%s: %r, %d references moved, code %d, OCRAM %d, SDRAM %d bytes%s; identical to the '
                       'original in the emulator' % (where, e.name, sum(rep['refs'].values()), nd['code'],
                                                     nd['iram'], nd['sram'],
                                                     '' if rep['layout'].get('sram', 'sram') == 'sram'
                                                     else ' (%s)' % rep['layout']['sram']))
            continue
        m = menu_index(op['menu'])
        where = 'op %d (%s %s/%s)' % (n, kind, MENUS[m], op.get('effect'))
        try:
            if kind == 'remove':
                e = lib.remove(m, op['effect'])
                log.append('%s: removed (preset id %#x)' % (where, e.id))
                warn.append('%s: presets that use %s load something else in its place on this firmware'
                            % (where, e.name))
            elif kind == 'move':
                lib.move(m, op['effect'], int(op['position']))
                log.append('%s: now at position %d' % (where, int(op['position'])))
            elif kind == 'rename':
                e = lib.find(m, op['effect'])
                e.name = op['to']
                log.append('%s: renamed to %r' % (where, e.name))
            elif kind == 'set':
                e = lib.find(m, op['effect'])
                for k in ('name', 'category', 'cost', 'link_id'):
                    if k in op:
                        setattr(e, k, op[k] if k in ('name', 'category') else (int(op[k], 0) if isinstance(op[k], str) else int(op[k])))
                        log.append('%s: %s = %r' % (where, k, op[k]))
            elif kind == 'param':
                e = lib.find(m, op['effect'])
                hits = [p for p in e.params if p.name.lower() == str(op['param']).lower()]
                if len(hits) != 1:
                    raise KeyError('parameter %r not found (has: %s)' % (op['param'], ', '.join(p.name for p in e.params)))
                p = hits[0]
                old = dict(p.as_dict())
                for k in PARAM_KEYS:
                    if k in op:
                        setattr(p, k, op[k] if k == 'name' else (int(op[k]) if k in ('idx', 'f1', 'f2', 'f3') else float(op[k])))
                if p.min < old['min'] or p.max > old['max']:
                    warn.append('%s/%s: range %g..%g is wider than the factory %g..%g - the module was not built '
                                'for it; try it in the emulator first' % (where, old['name'], p.min, p.max,
                                                                          old['min'], old['max']))
                if p.idx != old['idx']:
                    warn.append('%s/%s: idx changed - the knob now drives a different value inside the module'
                                % (where, old['name']))
                log.append('%s/%s: %s' % (where, old['name'], ', '.join('%s %r->%r' % (k, old[k], getattr(p, k))
                                                                        for k in PARAM_KEYS if old[k] != getattr(p, k))))
            else:
                raise ValueError('unknown op %r (add, copy, free-chain, vfx-slots, nam-slots, port, rename, set, param, move, remove)' % kind)
        except (KeyError, ValueError) as ex:
            raise ValueError('%s: %s' % (where, ex.args[0] if ex.args else ex)) from None
    return lib, log, warn
