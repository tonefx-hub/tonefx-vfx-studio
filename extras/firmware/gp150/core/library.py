"""GP-150 effect library (HTFW section d, flash 0x800000, copied to RAM at boot).

Index (little-endian):
    +0x00 u32 byte sum of lib[4 : lib[4]]            (checked by the app)
    +0x04 u32 0x18 + 4*ncat                          (checked by the app)
    +0x08 u32 size of the index = offset of the first entry
    +0x0C u32 total size                             (< 0x200000, the RAM buffer)
    +0x10 u32 0
    +0x14 u32 ncat = 12                              (clamped to 12 by the app)
    +0x18 u32 list_offset[ncat]
    list: u32 n, u32 entry_offset[n]                 (menu order as the pedal shows it)

Entry (pre-linked module, the GP-200 layout with the meta block re-arranged):
    +0x00 u32 0                 the app writes 0xFFAA0000 | index here when it loads the effect
    +0x04 u32 total size
    +0x08 u32 code offset       [code_off, code_off+code_size) -> the menu's ITCM code address
    +0x0C u32 code size         must be <= the menu window's code_cap
    +0x10 u32 meta offset (0x34)
    +0x14 u32 id                (informational; a few factory entries carry a stale copy)
    +0x18 u32 SROM base         (link-time symbol, not read by the app)
    +0x1C u32 Init    (Thumb address inside the code window)
    +0x20 u32 Process (Thumb address inside the code window)
    +0x24 u32 0xFFAA55AA
    +0x28 12 bytes  movw r0,#0; movt r0,#0; bx lr
    meta:
    +0x00 u32 id                the preset id: looked up by the app (0x4084)
    +0x04 u32 name offset       (entry-relative, NUL-terminated latin-1)
    +0x08 u32 category offset   (the menu tab label)
    +0x0C i32 link id           amps: id of their default cabinet; else -1
    +0x10 u16 DSP cost          summed over the 12 slots, a preset above 100 is refused
    +0x12 u16 number of parameters (<= 15)
    +0x14 u32 parameters offset
    parameter, 24 bytes: u32 name offset, f32 min, max, step, default, u8 idx (knob slot < 15),
                         u8 f1, u8 f2 (tempo-sync link), u8 f3 (display format)
    strings, NUL padding to 4, code, then the constant data -> the menu's SDRAM address
"""
import copy
import struct

MAGIC = 0xFFAA55AA
STUB = bytes.fromhex('40f20000c0f2000070470000')
META = 0x34
NCAT = 12
MAX_PARAMS = 15                  # 15 knob floats per chain slot (Init/Process get knobs[15])
MAX_COST = 100
LIB_RAM_BUFFER = 0x200000
NONE_ID = 0x06000003             # the "None" entry at index 0 of most menus

MENUS = ['PRE', 'WAH', 'DST', 'NS', 'AMP', 'NR', 'CAB', 'EQ', 'MOD', 'DLY', 'RVB', 'VOL']
SPECIAL_MENUS = {3: 'NS ClONE engine (captures)', 6: 'CAB IR engine', 11: 'output volume'}

# lengths proven on the pedal by the factory library; longer strings are refused unless forced,
# since the size of the UI buffers they are copied into has not been measured yet
FACTORY_MAX = {'name': 15, 'category': 11, 'param': 11}


# Extension points for custom-firmware packages (fw_*). The core imports none of them: a package registers itself when
# it is imported. Without it, a library holding its entries is refused (UnsupportedEntry).
#   entry_parsers: f(blob, offset, entry_at, tables) -> its entry, or None when the entry at `offset` is not its own.
#   An entry object may set `movable` (placed at run time: no window checks) and `trailing` (stored after the plain
#   entries, which include its `base`; its class packs them all: pack_trailing(entries, pos, where, raw) -> blobs).
entry_parsers = []


class UnsupportedEntry(ValueError):
    """an entry with a layout this process does not know: a firmware modified by a package that is not loaded"""


def _u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _cstr(b, o):
    return b[o:b.index(b'\0', o)].decode('latin1')


def menu_index(m):
    if isinstance(m, int):
        return m
    s = str(m).strip().upper()
    if s.isdigit():
        return int(s)
    aliases = {'N->S': 'NS', 'CLONE': 'NS', 'DRV': 'DST', 'DIST': 'DST', 'DYN': 'PRE', 'FX': 'PRE',
               'GATE': 'NR', 'DELAY': 'DLY', 'REVERB': 'RVB', 'VOLUME': 'VOL'}
    s = aliases.get(s, s)
    if s not in MENUS:
        raise ValueError('unknown menu %r (one of %s)' % (m, ', '.join(MENUS)))
    return MENUS.index(s)


class Param:
    __slots__ = ('name', 'min', 'max', 'step', 'default', 'idx', 'f1', 'f2', 'f3')

    def __init__(self, name, min, max, step, default, idx, f1=0xFF, f2=0, f3=0x15):
        self.name, self.min, self.max, self.step, self.default = name, min, max, step, default
        self.idx, self.f1, self.f2, self.f3 = idx, f1, f2, f3

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


class Entry:
    def __init__(self, raw):
        raw = bytes(raw)
        total, code_off, code_size, meta = struct.unpack_from('<4I', raw, 4)
        self.hid, self.srom, self.init, self.process, magic = struct.unpack_from('<5I', raw, 0x14)
        if magic != MAGIC or total != len(raw) or meta != META:
            raise ValueError('not a GP-150 effect entry (magic %#x, size %d/%d, meta %#x)' % (magic, total, len(raw), meta))
        self.stub = raw[0x28:0x34]
        self.id, no, co, self.link_id, self.cost, nparams, po = struct.unpack_from('<IIIiHHI', raw, META)
        self.name, self.category = _cstr(raw, no), _cstr(raw, co)
        self.params = []
        for i in range(nparams):
            pn, mn, mx, st, df, idx, f1, f2, f3 = struct.unpack_from('<I4f4B', raw, po + 24 * i)
            self.params.append(Param(_cstr(raw, pn), mn, mx, st, df, idx, f1, f2, f3))
        self.code = raw[code_off:code_off + code_size]
        self.const = raw[code_off + code_size:]
        self.raw = raw                     # kept until a field is edited: unedited entries pack byte-exact
        self._sig = self._signature()

    def _signature(self):
        return (self.hid, self.srom, self.init, self.process, self.stub, self.id, self.name, self.category,
                self.link_id, self.cost, tuple(tuple(p.as_dict().values()) for p in self.params), self.code, self.const)

    @property
    def edited(self):
        return self._signature() != self._sig

    def entry_points_in(self, code_addr):
        """True when Init and Process both land inside the code once it is copied to `code_addr`
        (the loader always copies the code to the start of the menu's window)"""
        hi = code_addr + len(self.code)
        return all(code_addr <= (a & ~1) < hi and a & 1 for a in (self.init, self.process))

    def pack(self):
        if not self.edited:
            return self.raw
        strings, seen = bytearray(), {}

        def s(t):
            if t not in seen:
                seen[t] = len(strings)
                strings.extend(t.encode('latin1') + b'\0')
            return seen[t]
        po = META + 0x18
        base = po + 24 * len(self.params)
        offs = [s(self.name), s(self.category)] + [s(p.name) for p in self.params]
        offs = [base + o for o in offs]
        recs = b''.join(struct.pack('<I4f4B', offs[2 + i], p.min, p.max, p.step, p.default, p.idx, p.f1, p.f2, p.f3)
                        for i, p in enumerate(self.params))
        body = bytearray(recs + strings)
        while (base - len(recs) + len(body)) % 4:
            body.append(0)
        code_off = po + len(body)
        total = code_off + len(self.code) + len(self.const)
        hdr = struct.pack('<5I', 0, total, code_off, len(self.code), META)
        hdr += struct.pack('<5I', self.hid, self.srom, self.init, self.process, MAGIC) + self.stub
        meta = struct.pack('<IIIiHHI', self.id, offs[0], offs[1], self.link_id, self.cost, len(self.params), po)
        return hdr + meta + bytes(body) + self.code + self.const

    @classmethod
    def build(cls, *, id, name, category, params, code, const=b'', init, process, cost, link_id=-1, srom=0):
        """A new entry from a module linked at a menu window (see sdk/). params: Param or dict."""
        ps = [p if isinstance(p, Param) else Param(**p) for p in params]
        e = cls.__new__(cls)
        e.hid, e.srom, e.init, e.process, e.stub = id, srom, init, process, STUB
        e.id, e.name, e.category, e.link_id, e.cost, e.params = id, name, category, link_id, cost, ps
        e.code, e.const, e.raw, e._sig = bytes(code), bytes(const), None, None
        return e

    def as_dict(self):
        return dict(id='%#010x' % self.id, name=self.name, category=self.category, cost=self.cost,
                    link_id=self.link_id, code_size=len(self.code), const_size=len(self.const),
                    init='%#x' % self.init, process='%#x' % self.process,
                    params=[p.as_dict() for p in self.params])


class Library:
    def __init__(self, blob):
        blob = bytes(blob)
        csum, cat_off, idx_size, total, z, ncat = struct.unpack_from('<6I', blob, 0)
        if total != len(blob):
            raise ValueError('library size %d, index says %d' % (len(blob), total))
        if cat_off != 0x18 + 4 * ncat:
            raise ValueError('bad index header')
        if sum(blob[4:cat_off]) != csum:
            raise ValueError('index checksum mismatch')
        self.ncat = ncat
        self.menus = []
        cache, tables = {}, {}

        def entry_at(eo):
            if eo not in cache:
                for parse in entry_parsers:
                    e = parse(blob, eo, entry_at, tables)
                    if e is not None:
                        break
                else:
                    try:
                        e = Entry(blob[eo:eo + _u32(blob, eo + 4)])
                    except ValueError as ex:
                        if blob[eo + 0x24:eo + 0x28] != struct.pack('<I', MAGIC):
                            raise
                        raise UnsupportedEntry('unsupported library entry at %#x (modified firmware?): %s' % (eo, ex)) from ex
                cache[eo] = e
            return cache[eo]
        for c in range(ncat):
            lo = _u32(blob, 0x18 + 4 * c)
            n = _u32(blob, lo)
            self.menus.append([entry_at(_u32(blob, lo + 4 + 4 * k)) for k in range(n)])
        self.original = blob

    # ---- queries -------------------------------------------------------------------------
    def entries(self):
        for m, row in enumerate(self.menus):
            for k, e in enumerate(row):
                yield m, k, e

    def find(self, menu, name):
        m = menu_index(menu)
        hits = [e for e in self.menus[m] if e.name.lower() == str(name).lower()]
        if not hits:
            raise KeyError('no effect %r in menu %s' % (name, MENUS[m]))
        if len(hits) > 1:
            raise KeyError('%d effects named %r in menu %s' % (len(hits), name, MENUS[m]))
        return hits[0]

    def fits_window(self, menu, code_addr, code_cap):
        """every entry of `menu` has its entry points inside [code_addr, code_addr + code_cap)"""
        row = self.menus[menu]
        fixed = [e for e in row if not getattr(e, 'movable', False)]
        if fixed:
            return all(len(e.code) <= code_cap and e.entry_points_in(code_addr) for e in fixed)
        # a menu of movable entries only: its own effects record the window they were linked for (src)
        return any(e.src[:2] == (code_addr, code_cap) for e in row)

    # ---- edits ---------------------------------------------------------------------------
    def remove(self, menu, name):
        m = menu_index(menu)
        e = self.find(m, name)
        if e.id == NONE_ID and self.menus[m].index(e) == 0:
            raise ValueError('the None entry of %s is the empty slot; it cannot be removed' % MENUS[m])
        if len(self.menus[m]) == 1:
            raise ValueError('menu %s would be left empty' % MENUS[m])
        self.menus[m].remove(e)
        return e

    def move(self, menu, name, position):
        m = menu_index(menu)
        e = self.find(m, name)
        row = self.menus[m]
        row.remove(e)
        first = 1 if row and row[0].id == NONE_ID else 0
        row.insert(max(first, min(position, len(row))), e)

    def add(self, menu, entry, position=None):
        m = menu_index(menu)
        row = self.menus[m]
        row.insert(len(row) if position is None else position, entry)

    # ---- output --------------------------------------------------------------------------
    def pack(self):
        ncat = len(self.menus)
        lists_size = sum(4 + 4 * len(r) for r in self.menus)
        idx_size = 0x18 + 4 * ncat + lists_size
        order, trailing, where = [], [], {}
        for row in self.menus:
            for e in row:
                if id(e) not in where:
                    where[id(e)] = None
                    (trailing if getattr(e, 'trailing', False) else order).append(e)
        for t in trailing:                               # an original listed in no menu still has to be stored
            if id(t.base) not in where:
                where[id(t.base)] = None
                order.append(t.base)
        blobs, pos, raw = [], idx_size, {}
        for e in order:
            b = e.pack()
            where[id(e)] = pos
            raw[id(e)] = b
            blobs.append(b)
            pos += len(b)
        if trailing:
            more = type(trailing[0]).pack_trailing(trailing, pos, where, raw)
            blobs += more
            pos += sum(len(b) for b in more)
        idx = bytearray(struct.pack('<6I', 0, 0x18 + 4 * ncat, idx_size, pos, 0, ncat))
        idx += b'\0' * (4 * ncat)
        for c, row in enumerate(self.menus):
            struct.pack_into('<I', idx, 0x18 + 4 * c, len(idx))
            idx += struct.pack('<I', len(row)) + b''.join(struct.pack('<I', where[id(e)]) for e in row)
        struct.pack_into('<I', idx, 0, sum(idx[4:0x18 + 4 * ncat]))
        return bytes(idx) + b''.join(blobs)

    def validate(self, windows, flash_room=None, force_lengths=False):
        """Everything the app checks, plus what keeps an edit inside what the factory proves safe.
        Returns (errors, warnings)."""
        err, warn = [], []
        if len(self.menus) != NCAT:
            err.append('the app expects %d menus, library has %d' % (NCAT, len(self.menus)))
        total = len(self.pack())
        if total >= LIB_RAM_BUFFER:
            err.append('library is %#x bytes, the RAM copy holds < %#x' % (total, LIB_RAM_BUFFER))
        if flash_room is not None and total > flash_room:
            err.append('library is %#x bytes, flash has room for %#x' % (total, flash_room))
        for m, row in enumerate(self.menus):
            w = windows[m]
            ids = {}
            for e in row:
                tag = '%s/%s' % (MENUS[m], e.name)
                fixed = not getattr(e, 'movable', False)   # movable: custom firmware places it at run time
                if fixed and len(e.code) > w.code_cap:
                    err.append('%s: code %#x bytes, window holds %#x' % (tag, len(e.code), w.code_cap))
                if fixed and not e.entry_points_in(w.code):
                    err.append('%s: Init %#x / Process %#x are not inside the %s window code at %#x+%#x (a module '
                               'only runs in the menu it was linked for)' % (tag, e.init, e.process, MENUS[m],
                                                                             w.code, len(e.code)))
                if fixed and w.sram_size and len(e.const) > w.sram_size:
                    err.append('%s: constants %#x bytes, SDRAM window %#x' % (tag, len(e.const), w.sram_size))
                if len(e.params) > MAX_PARAMS:
                    err.append('%s: %d parameters, a slot holds %d' % (tag, len(e.params), MAX_PARAMS))
                idxs = [p.idx for p in e.params]
                if len(set(idxs)) != len(idxs) or any(i >= MAX_PARAMS for i in idxs):
                    err.append('%s: parameter idx must be unique and < %d' % (tag, MAX_PARAMS))
                if not 0 <= e.cost <= MAX_COST:
                    err.append('%s: DSP cost %d outside 0..%d' % (tag, e.cost, MAX_COST))
                for p in e.params:
                    if not (p.min <= p.default <= p.max) or p.step <= 0:
                        err.append('%s/%s: need min <= default <= max and step > 0' % (tag, p.name))
                lens = [('name', e.name), ('category', e.category)] + [('param', p.name) for p in e.params]
                for kind, t in lens:
                    if len(t) > FACTORY_MAX[kind]:
                        (warn if force_lengths else err).append(
                            '%s: %s %r is %d chars, the factory never uses more than %d' % (
                                tag, kind, t, len(t), FACTORY_MAX[kind]))
                    try:
                        t.encode('latin1')
                    except UnicodeEncodeError:
                        err.append('%s: %r is not latin-1' % (tag, t))
                if e.id in ids and not (m in SPECIAL_MENUS):
                    warn.append('%s: id %#x also used by %s (presets resolve to the first)' % (tag, e.id, ids[e.id]))
                ids.setdefault(e.id, e.name)
        return err, warn


def diff(a, b):
    """human-readable differences between two libraries (by menu/name)"""
    out = []
    key = lambda e: (e.id, e.code, e.const)                  # the module itself, whatever it is called
    for m in range(min(len(a.menus), len(b.menus))):
        ra, rb = a.menus[m], b.menus[m]
        kb = {}
        for e in rb:
            kb.setdefault(key(e), []).append(e)
        pairs, gone = [], []
        for ea in ra:
            lst = kb.get(key(ea))
            if lst:
                pairs.append((ea, lst.pop(0)))
            else:
                gone.append(ea)
        matched = {id(eb) for _, eb in pairs}
        out += ['%s: - %s' % (MENUS[m], e.name) for e in gone]
        out += ['%s: + %s' % (MENUS[m], e.name) for e in rb if id(e) not in matched]
        order_a = [id(eb) for _, eb in pairs]
        if order_a != [id(e) for e in rb if id(e) in matched]:
            out.append('%s: order changed' % MENUS[m])
        for ea, eb in pairs:
            tag = '%s/%s' % (MENUS[m], ea.name)
            if ea.name != eb.name:
                out.append('%s: renamed to %s' % (tag, eb.name))
            for f in ('category', 'cost', 'link_id'):
                if getattr(ea, f) != getattr(eb, f):
                    out.append('%s: %s %r -> %r' % (tag, f, getattr(ea, f), getattr(eb, f)))
            pa, pb = [p.as_dict() for p in ea.params], [p.as_dict() for p in eb.params]
            for x, y in zip(pa, pb):
                ch = ['%s %g->%g' % (k, x[k], y[k]) if isinstance(x[k], float) else '%s %r->%r' % (k, x[k], y[k])
                      for k in x if x[k] != y[k]]
                if ch:
                    out.append('%s/%s: %s' % (tag, x['name'], ', '.join(ch)))
            if len(pa) != len(pb):
                out.append('%s: %d -> %d parameters' % (tag, len(pa), len(pb)))
    return out


def clone(lib):
    return copy.deepcopy(lib)
