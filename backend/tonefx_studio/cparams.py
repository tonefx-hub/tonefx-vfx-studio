"""The knobs of a portable effect, read from and written to its C source.

A portable effect (vfx_effect.h) declares its knobs in the code:

    static const struct vfx_param params[] = {
        { .name = "Time", .min = 20, .max = MAX_MS, .step = 1, .def = 380, .unit = VFX_MS, .flags = VFX_BUFFER_LIMITED },
    };

That list is what every pedal reads, so it is the source of truth; screens show it and may edit it. `write` changes only the
fields that changed: flags, macros, comments and the layout somebody typed stay. Values may be numbers, #defines, enums and simple
arithmetic on them; anything else is Unreadable (the effect still compiles, only the knobs cannot be edited from outside the code).
"""
import ast
import re

UNITS = ('NONE', 'PERCENT', 'DB', 'MS', 'HZ', 'DEGREES', 'PAN', 'KHZ', 'S')
MAX_PARAMS = 15
SYNCED = 'VFX_TEMPO_SYNCED'
NUMBERS = {'min': 'min', 'max': 'max', 'step': 'step', 'default': 'def'}       # our name -> the C field
_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]vfx_effect\.h[>"]', re.M)
_ARRAY = re.compile(r'\bstruct\s+vfx_param\s+\w+\s*\[[^\]]*\]\s*=\s*\{')
_EFFECT = re.compile(r'\bVFX_EFFECT\s*=\s*\{')
_DEFINE = re.compile(r'^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+(.+?)[ \t]*$', re.M)
_ENUM = re.compile(r'\benum\b\s*\w*\s*\{([^{}]*)\}')
_FIELD = re.compile(r'\s*\.\s*(\w+)\s*=\s*')
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')
_ESCAPE = re.compile(r'\\(x[0-9a-fA-F]+|[0-7]{1,3}|.)')
_ESCAPES = {'n': '\n', 't': '\t', 'r': '\r'}
_KNOWN = {'VFX_MIN_RATE': 44100, 'VFX_MAX_RATE': 48000, 'VFX_MAX_FRAMES': 64, 'NULL': 0}


class Unreadable(Exception):
    """the knob list is there but is not written in a way this module understands (message in Portuguese, for the user)"""


def is_portable(source):
    return _INCLUDE.search(source) is not None


def has_knobs(source):
    return _ARRAY.search(_masked(source)) is not None


def _masked(source):
    """the source with comments and the inside of strings blanked, same length: what the structure is searched in"""
    out, i, n = list(source), 0, len(source)

    def blank(a, b):
        for k in range(a, min(b, n)):
            if out[k] != '\n':
                out[k] = ' '
    while i < n:
        if source.startswith('//', i):
            j = source.find('\n', i)
            j = n if j < 0 else j
            blank(i, j)
        elif source.startswith('/*', i):
            j = source.find('*/', i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
        elif source[i] in '"\'':
            j = i + 1
            while j < n and source[j] != source[i] and source[j] != '\n':
                j += 2 if source[j] == '\\' else 1
            blank(i + 1, j)
            j += 1
        else:
            j = i + 1
        i = j
    return ''.join(out)


def _close(mask, at):
    """index of the brace that closes the one opened just before `at`"""
    depth = 1
    for i in range(at, len(mask)):
        depth += {'{': 1, '}': -1}.get(mask[i], 0)
        if not depth:
            return i
    raise Unreadable('chave sem fechamento em params[]')


def _split(mask, a, b):
    """the comma separated parts of mask[a:b] at the outer level -> [(start, end)] without the blank ones"""
    out, depth, start = [], 0, a
    for i in range(a, b + 1):
        c = mask[i] if i < b else ','
        if c in '({[':
            depth += 1
        elif c in ')}]':
            depth -= 1
        elif c == ',' and not depth:
            if mask[start:i].strip():
                out.append((start, i))
            start = i + 1
    return out


def _constants(source, mask):
    """#define NAME expression and enum constants -> {name: text or number}"""
    out = dict(_KNOWN)
    plain = re.sub(r'/\*.*?\*/|//[^\n]*', ' ', source, flags=re.S)
    for m in _DEFINE.finditer(plain):
        out[m[1]] = m[2]
    for m in _ENUM.finditer(mask):
        last = None
        for item in m[1].split(','):
            name, _, value = (x.strip() for x in item.partition('='))
            if name:
                last = value or ('0' if last is None else '(%s) + 1' % last)
                out[name] = last
    return out


def _number(text, constants, depth=0):
    """the value of a constant expression"""
    if depth > 8:
        raise Unreadable('constante definida em círculo')
    clean = re.sub(r'\(\s*(?:float|int|unsigned|uint32_t|int32_t)\s*\)', ' ', text.strip())
    clean = re.sub(r'\b(0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)[fFuUlL]*\b', r'\1', clean)
    clean = re.sub(r'(\d\.)[fF]\b', r'\1', clean)                  # "1.f"
    try:
        tree = ast.parse(clean, mode='eval').body
    except (SyntaxError, ValueError):
        raise Unreadable('valor que não sei ler: %s' % text.strip()[:60])

    def value(e):
        if isinstance(e, ast.Constant) and type(e.value) in (int, float):
            return e.value
        if isinstance(e, ast.UnaryOp) and isinstance(e.op, (ast.USub, ast.UAdd)):
            return -value(e.operand) if isinstance(e.op, ast.USub) else value(e.operand)
        if isinstance(e, ast.Name) and e.id in constants:
            c = constants[e.id]
            return c if isinstance(c, (int, float)) else _number(c, constants, depth + 1)
        if isinstance(e, ast.BinOp):
            a, b = value(e.left), value(e.right)
            if isinstance(e.op, ast.Add):
                return a + b
            if isinstance(e.op, ast.Sub):
                return a - b
            if isinstance(e.op, ast.Mult):
                return a * b
            if isinstance(e.op, ast.Div) and b:
                return int(a / b) if isinstance(a, int) and isinstance(b, int) else a / b       # C's integer division
        raise Unreadable('valor que não sei ler: %s' % text.strip()[:60])
    return value(tree)


def _tidy(v):
    v = float('%.7g' % float(v))
    return int(v) if v.is_integer() else v


def _text(text):
    """one or more adjacent C strings -> their text"""
    parts = _STRING.findall(text)
    if not parts or _STRING.sub('', text).strip():
        raise Unreadable('texto que não sei ler: %s' % text.strip()[:60])

    def esc(m):
        e = m[1]
        if e[0] == 'x':
            return chr(int(e[1:], 16) & 0xFF)
        return chr(int(e, 8) & 0xFF) if e[0] in '01234567' else _ESCAPES.get(e, e)
    return ''.join(_ESCAPE.sub(esc, p[1:-1]) for p in parts)


def _fields(source, mask, a, b):
    """.name = value fields of an initialiser -> {name: (start of the value, end)}"""
    out = {}
    for s, e in _split(mask, a, b):
        m = _FIELD.match(mask, s, e)
        if not m:
            raise Unreadable('use a forma { .name = "...", .min = ..., ... } em params[]')
        end = e
        while end > m.end() and mask[end - 1].isspace():          # a comment after the value is not the value
            end -= 1
        out[m[1]] = (m.end(), end)
    return out


def _entries(source):
    """-> (mask, start and end of the list's inside, [(open brace, end after the close brace, fields)], constants)"""
    mask = _masked(source)
    found = _ARRAY.search(mask)
    if not found:
        raise Unreadable('o código não tem a lista static const struct vfx_param params[] = { ... };')
    a = found.end()
    b = _close(mask, a)
    entries = []
    for s, e in _split(mask, a, b):
        s += len(mask[s:e]) - len(mask[s:e].lstrip())
        if mask[s] != '{':
            raise Unreadable('cada knob de params[] precisa estar entre chaves')
        entries.append((s, _close(mask, s + 1) + 1))
    return mask, a, b, [(s, e, _fields(source, mask, s + 1, e - 1)) for s, e in entries], _constants(source, mask)


def _flags(text):
    names = [f.strip(' ()\t\r\n') for f in text.split('|')]
    if names == ['0']:
        return []
    if not all(re.fullmatch(r'VFX_\w+', f) for f in names):
        raise Unreadable('flags que não sei ler: %s' % text.strip()[:60])
    return names


def _param(source, fields, constants):
    raw = {k: source[a:b] for k, (a, b) in fields.items()}
    if 'name' not in raw:
        raise Unreadable('todo knob precisa de .name')
    p = {'name': _text(raw['name'])}
    for ours, c in NUMBERS.items():
        p[ours] = _tidy(_number(raw[c], constants)) if c in raw else 0
    unit = raw.get('unit', 'VFX_NONE').strip()
    if unit.replace('VFX_', '', 1) not in UNITS:
        raise Unreadable('unidade que não sei ler: %s' % unit[:40])
    p['unit'] = unit.replace('VFX_', '', 1)
    p['flags'] = _flags(raw['flags']) if 'flags' in raw else []
    if raw.get('options', 'NULL').strip() not in ('NULL', '0'):
        p['options'] = [o for o in _text(raw['options']).split('\0') if o]
    if raw.get('suffix', 'NULL').strip() not in ('NULL', '0'):
        p['suffix'] = _text(raw['suffix'])
    if SYNCED in p['flags']:
        p['sync'] = int(_number(raw.get('sync_param', '0'), constants))
    return p


def read(source):
    """-> [{name, min, max, step, default, unit, flags, options?, suffix?, sync? (index of its switch)}]; Unreadable"""
    _, _, _, entries, constants = _entries(source)
    if len(entries) > MAX_PARAMS:
        raise Unreadable('no máximo %d knobs' % MAX_PARAMS)
    out = [_param(source, f, constants) for _, _, f in entries]
    if any(not 0 <= p.get('sync', 0) < len(out) for p in out):
        raise Unreadable('.sync_param aponta para um knob que não existe')
    return out


# ---- writing

def _c_text(t):
    return '"%s"' % ''.join('\\' + c if c in '"\\' else c if ' ' <= c <= '~' else ''.join('\\%03o' % b for b in c.encode('utf-8'))
                            for c in t)


def _c_number(v):
    v = _tidy(v)
    return str(v) if isinstance(v, int) else (lambda s: s if '.' in s or 'e' in s else s + '.0')(repr(v)) + 'f'


def _values(p):
    """the C fields of a knob, in the order they are written; a field that is not needed is None"""
    out = {'name': _c_text(p['name'])}
    out.update({c: _c_number(p[ours]) for ours, c in NUMBERS.items()})
    out['unit'] = 'VFX_' + p['unit'] if p.get('unit', 'NONE') != 'NONE' else None
    out['flags'] = ' | '.join(p.get('flags') or []) or None
    out['sync_param'] = str(p['sync']) if 'sync' in p else None
    # "\000" and not "\0": an option that starts with a digit would join the escape
    out['options'] = '"%s"' % ''.join(_c_text(o)[1:-1] + ('\\000' if (n + 1 < len(p['options']) and p['options'][n + 1][:1].isdigit())
                                                          else '\\0') for n, o in enumerate(p['options'])) if p.get('options') else None
    out['suffix'] = _c_text(p['suffix']) if p.get('suffix') else None
    return out


def _fresh(p):
    return '{ %s }' % ', '.join('.%s = %s' % (k, v) for k, v in _values(p).items() if v is not None)


def _edited(source, mask, entry, before, after):
    """the text of one entry with only the fields that differ rewritten"""
    s, e, fields = entry
    if before == after:
        return source[s:e]
    old, new = _values(before), _values(after)
    text, base, tail = source[s:e], s, []
    for k in sorted(new, key=lambda k: fields.get(k, (0, 0))[0], reverse=True):         # from the end, so offsets hold
        if old[k] == new[k]:
            continue
        if k not in fields:
            if new[k] is not None:
                tail.insert(0, '.%s = %s' % (k, new[k]))
            continue
        a, b = fields[k]
        if new[k] is not None:
            text = text[:a - base] + new[k] + text[b - base:]
            continue
        a = mask.rindex('.', s, a)                                                       # the field goes, with one comma
        c = b
        while mask[c].isspace():
            c += 1
        if mask[c] == ',':
            b = c + 1
            while source[b] in ' \t':
                b += 1
        else:
            comma = mask.rfind(',', s, a)
            a = comma if comma >= 0 else a
        text = text[:a - base] + text[b - base:]
    if tail:
        body = text[:-1].rstrip()
        last = _masked(body).rstrip()
        text = body[:len(last)].rstrip(',') + ', ' + ', '.join(tail) + body[len(last):] + ' }'
    return text


def write(source, params, moved=None):
    """the source with the knobs `params` (as `read` gives them). `moved[i]` is the index params[i] has in the source today, or None
    for a new one (default: matched by name, then by place)"""
    if len(params) > MAX_PARAMS:
        raise Unreadable('no máximo %d knobs' % MAX_PARAMS)
    mask, a, b, entries, constants = _entries(source)
    now = [_param(source, f, constants) for _, _, f in entries]
    moved = match([p['name'] for p in now], [p['name'] for p in params]) if moved is None else moved
    texts = [_edited(source, mask, entries[m], now[m], p) if m is not None else _fresh(p) for p, m in zip(params, moved)]
    if moved == list(range(len(entries))):                         # same knobs in the same places: what is between them stays
        out, at = '', a
        for (s, e, _), t in zip(entries, texts):
            out += source[at:s] + t
            at = e
        return source[:a] + out + source[at:]
    return source[:a] + ''.join('\n    %s,' % t for t in texts) + '\n' + source[b:]


def apply(source, params, moved=None):
    """`write` for knobs edited on a screen, which may leave out what it does not show: flags and tempo links stay as they are in the
    source (the links follow their switch when knobs change places, and go when it is removed)"""
    now = read(source)
    moved = match([p['name'] for p in now], [p['name'] for p in params]) if moved is None else moved
    place = {m: i for i, m in enumerate(moved) if m is not None}
    out = []
    for p, m in zip(params, moved):
        was = now[m] if m is not None else {}
        q = {'unit': was.get('unit', 'NONE'), **p, 'flags': list(p.get('flags', was.get('flags', [])))}
        q.pop('sync', None)
        if (q['min'], q['max']) != (0, 1) or 'VFX_SWITCH' not in q['flags']:
            q['flags'] = [f for f in q['flags'] if f not in ('VFX_SWITCH', 'VFX_TAIL_SWITCH')]      # no longer an on/off knob
        if SYNCED in q['flags']:
            if was.get('sync') in place:
                q['sync'] = place[was['sync']]
            else:
                q['flags'].remove(SYNCED)
        out.append(q)
    return write(source, out, moved)


def match(old, new):
    """for each name of `new`, its index in `old`: the same name; with as many knobs as before, a new name in the place of one that
    went is that one renamed; None when it is another knob"""
    out = [old.index(n) if n in old else None for n in new]
    if len(old) == len(new):
        out = [i if m is None and old[i] not in new else m for i, m in enumerate(out)]
    return out


def set_header(source, **fields):
    """the effect's own fields in VFX_EFFECT = { ... }: name=, category= (texts) and block= (VFX_...)"""
    for key, value in fields.items():
        mask = _masked(source)
        m = _EFFECT.search(mask)
        if not m:
            return source
        end = _close(mask, m.end())
        for s, e in _split(mask, m.end(), end):
            f = _FIELD.match(mask, s, e)
            if f and f[1] == key:
                text = value if key == 'block' else _c_text(value)
                stop = e
                while mask[stop - 1].isspace():
                    stop -= 1
                source = source[:f.end()] + text + source[stop:]
                break
    return source
