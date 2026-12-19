"""Web interface for live mode: the chain, its knobs and the audio status in a browser.

    gp web FW.bin [MENU:Effect ...] [--fx manifest.json] [--perf] [--port 8150]

Same engine as `gp live`, and the audio devices/channels can be changed from the page (core.live.Engine); the page talks to it over a small JSON API and
gets the status as Server-Sent Events. The API is open to other origins (CORS `*`), so another web
app can drive the live chain; it listens on 127.0.0.1 unless --host says otherwise. Sessions can only
name the C effect manifests the server already knows, so no caller can make it compile other files.
"""
import glob
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import live
from .library import MENUS

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..'))
PAGE = os.path.join(HERE, 'web', 'index.html')
UNITS = {0x19: 'ms', 0x22: 'Hz'}


def _is_manifest(path):
    """an effect manifest: fx-studio's `manifest.json`, or any .json with "sources" and "params" (the older
    <effect>/<effect>.json). Other JSON in an effect folder (preview.json, fxstudio.json) is not one."""
    if os.path.basename(path) == 'manifest.json':
        return True
    try:
        with open(path) as f:
            m = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(m, dict) and 'sources' in m and 'params' in m


def _db(x):
    import math
    return None if x <= 0 else round(20 * math.log10(x), 1)


class Session:
    """chain + engine + what the page needs to draw them; every mutation bumps `version`"""

    def __init__(self, project, chain, engine, manifests=()):
        self.project, self.chain, self.engine = project, chain, engine
        self.version = 1
        self.lock = threading.Lock()                 # serialises mutations (not the audio)
        self.uid = 0
        self.meta = {}                               # id(slot) -> {uid, source}
        self.manifests = sorted(set(os.path.abspath(m) for m in manifests) |
                                set(os.path.abspath(m) for m in glob.glob(os.path.join(ROOT, '..', '..', 'examples', 'fx', '*', '*.json'))
                                    if _is_manifest(m)))
        self.building = None
        self.message = None
        for s in chain.slots:
            man = getattr(s, 'manifest', None)
            self._register(s, 'fx' if man else 'factory', man)

    def _register(self, slot, source, manifest=None):
        self.uid += 1
        self.meta[id(slot)] = dict(uid=self.uid, source=source, manifest=manifest)

    def _slot(self, uid):
        for s in self.chain.slots:
            if self.meta[id(s)]['uid'] == int(uid):
                return s
        raise KeyError('slot %s not in the chain' % uid)

    # ---- views --------------------------------------------------------------------------------
    def state(self):
        slots = []
        for s in self.chain.slots:
            m = self.meta[id(s)]
            ps = []
            for p in s.entry.params:
                kind = 'toggle' if (p.min, p.max, p.step) == (0, 1, 1) else (
                    'stepper' if p.step >= 1 and p.max - p.min <= 8 and float(p.step).is_integer() else 'slider')
                ps.append(dict(name=p.name, min=p.min, max=p.max, step=p.step, default=p.default,
                               value=s.emu.slots[p.idx], unit=UNITS.get(p.f3, ''), kind=kind))
            slots.append(dict(uid=m['uid'], menu=MENUS[s.menu], name=s.entry.name, category=s.entry.category,
                              cost=s.entry.cost, enabled=s.enabled, source=m['source'],
                              manifest=os.path.relpath(m['manifest'], ROOT) if m['manifest'] else None, params=ps,
                              ir=s.ir))
        e = self.engine
        return dict(version=self.version, slots=slots, muted=self.chain.muted, audio=self.audio(),
                    in_db=_db(self.chain.in_gain) or 0.0,
                    out_db=_db(self.chain.out_gain) or 0.0, engine=e.description if e else None,
                    latency=list(e.latency) if e and e.latency else None, building=self.building,
                    message=self.message, total_cost=sum(s.entry.cost for s in self.chain.slots))

    def catalog(self):
        lib = self.project.library
        menus = [dict(menu=MENUS[m], effects=[dict(name=e.name, category=e.category, cost=e.cost)
                                              for e in lib.menus[m] if e.name != 'None'])
                 for m in range(len(lib.menus)) if m != live.NS_MENU]
        bank = live.ir_bank(self.project)
        irs = [dict(name=i['name'], category=i['category'], factory=i['name'] in bank.factory) for i in bank.names()]
        return dict(menus=menus, manifests=[os.path.relpath(m, ROOT) for m in self.manifests], irs=irs)

    def status(self):
        st = self.engine.take_stats() if self.engine else {}
        return dict(version=self.version, worst=round(st.get('worst', 0), 2), budget=round(st.get('budget', 0), 2),
                    xruns=st.get('xruns', 0), clip=st.get('clip', 0), err=st.get('err'),
                    peak_in=_db(st.get('peak_in', 0)), peak_out=_db(st.get('peak_out', 0)),
                    building=self.building)

    # ---- mutations ----------------------------------------------------------------------------
    def _bump(self, msg=None):
        self.version += 1
        self.message = msg

    def set_param(self, uid, name, value):
        s = self._slot(uid)
        with self.chain.lock:
            n, v = s.set(name, value)
        self._bump()
        return dict(name=n, value=v)

    def set_ir(self, uid, name):
        s = self._slot(uid)
        with self.chain.lock:
            n = s.set_ir(name)
        self._bump('%s: IR %s' % (s.label, n))
        return dict(ir=n)

    def upload_ir(self, name, data, uid=None):
        """a WAV impulse response sent by the page (base64); saved in irs/ and, with uid, loaded"""
        import base64
        blob = base64.b64decode(data)
        bank = live.ir_bank(self.project)
        n = bank.add(name, blob)
        if uid is not None:
            return self.set_ir(uid, n)
        self._bump('IR %s adicionada' % n)
        return dict(ir=n)

    def set_enabled(self, uid, on):
        self._slot(uid).enabled = bool(on)
        self._bump()

    def set_mute(self, on):
        self.chain.muted = bool(on)
        self._bump()

    def audio(self):
        e = self.engine
        cfg = dict(e.config) if e else {}
        if e:
            cfg.update(in_name=e.dinfo['name'], out_name=e.oinfo['name'], n_in=e.n_in,
                       n_out=e.oinfo['max_output_channels'], same_device=e.odev == e.dev)
        return cfg

    def reconfigure(self, changes):
        """reopen the audio with new devices/channels/block; the chain is kept. If the new
        configuration does not open, the previous one is restored and the error reported."""
        old = self.engine
        cfg = dict(old.config) if old else dict(device='GP-150', in_ch=2, out_chs=[1, 2], out_device=None,
                                                blocksize=512)
        for k in ('device', 'in_ch', 'out_chs', 'out_device', 'blocksize'):
            if k in changes:
                cfg[k] = changes[k]
        if not cfg.get('out_device') or cfg['out_device'] == cfg['device']:
            cfg['out_device'] = None
        cfg['in_ch'] = int(cfg['in_ch'])
        cfg['blocksize'] = int(cfg['blocksize'])
        cfg['out_chs'] = [int(x) for x in cfg['out_chs']][:2]
        if len(cfg['out_chs']) != 2:
            raise ValueError('out_chs needs two channels (left, right)')
        with self.lock:
            if old:
                old.stop()
            try:
                eng = live.Engine(self.chain, cfg['device'], cfg['in_ch'], cfg['out_chs'], cfg['out_device'],
                                  cfg['blocksize'])
                eng.start()
            except Exception as ex:
                if old:
                    try:
                        old.start()
                    except Exception:                        # previous device gone as well
                        self.engine = None
                self._bump('áudio: %s' % (ex.args[0] if ex.args else ex))
                raise ValueError('não consegui abrir o áudio: %s' % (ex.args[0] if ex.args else ex))
            self.engine = eng
        self._bump('áudio: ' + eng.description)

    def set_gain(self, which, db):
        g = 10 ** (float(db) / 20)
        if which == 'in':
            self.chain.in_gain = g
        else:
            self.chain.out_gain = g
        self._bump()

    def reset(self, uid):
        s = self._slot(uid)
        with self.chain.lock:
            for p in s.entry.params:
                s.emu.set(p.name, p.default)
            if s.ir is not None:                         # CAB: Precision is read in Init
                s.emu.init()
        self._bump()

    def reinit(self, uid):
        """call Init again: clears delay lines and other state, like a preset load on the pedal"""
        s = self._slot(uid)
        with self.chain.lock:
            s.emu.init()
        self._bump('%s reiniciado (Init)' % s.label)

    def remove(self, uid):
        s = self._slot(uid)
        with self.chain.lock:
            self.chain.slots.remove(s)
        self._bump('%s removido' % s.label)

    def move(self, uid, delta):
        s = self._slot(uid)
        with self.chain.lock:
            lst = self.chain.slots
            i = lst.index(s)
            j = max(0, min(len(lst) - 1, i + int(delta)))
            lst.insert(j, lst.pop(i))
        self._bump()

    def add_factory(self, menu, name):
        slot = live.Slot(self.project, menu, name)           # built outside the audio lock
        with self.chain.lock:
            self.chain.slots.append(slot)
        self._register(slot, 'factory')
        self._bump('%s adicionado' % slot.label)

    def add_manifest(self, rel):
        path = os.path.abspath(os.path.join(ROOT, rel))
        if path not in self.manifests:
            raise ValueError('manifest %r is not one of the known ones' % rel)
        if self.building:
            raise ValueError('already building %s' % self.building)
        self.building = rel
        self._bump()

        def work():
            from . import sdk
            try:
                m, e, rep = sdk.build(path, self.project, log=lambda s: None)
                slot = live.Slot(self.project, m, e)
                with self.chain.lock:
                    self.chain.slots.append(slot)
                self._register(slot, 'fx', path)
                msg = '%s compilado e adicionado (custo %d, %d bytes de código)' % (slot.label, e.cost,
                                                                                   rep['usage']['code'])
            except Exception as ex:                          # compile errors go to the page
                msg = 'falhou: %s' % (ex.args[0] if ex.args else ex)
            self.building = None
            self._bump(msg)
        threading.Thread(target=work, daemon=True).start()

    def export(self):
        out = []
        for s in self.chain.slots:
            m = self.meta[id(s)]
            item = dict(enabled=s.enabled, values={p.name: s.emu.slots[p.idx] for p in s.entry.params})
            if s.ir is not None:
                item['ir'] = s.ir
            if m['source'] == 'fx' and m['manifest']:
                item['manifest'] = os.path.relpath(m['manifest'], ROOT)
            else:
                item['effect'] = '%s:%s' % (MENUS[s.menu], s.entry.name)
            out.append(item)
        return dict(fx_valeton_gp150_session=1, in_db=_db(self.chain.in_gain) or 0.0, out_db=_db(self.chain.out_gain) or 0.0,
                    chain=out)

    def load(self, data):
        """replace the chain with an exported session (C effects are rebuilt synchronously)"""
        from . import sdk
        slots, metas = [], []
        for item in data.get('chain', []):
            if 'manifest' in item:
                path = os.path.abspath(os.path.join(ROOT, item['manifest']))
                if path not in self.manifests:
                    raise ValueError('manifest %r is not one of the known ones' % item['manifest'])
                m, e, _ = sdk.build(path, self.project, log=lambda s: None)
                slot = live.Slot(self.project, m, e)
                metas.append(('fx', path))
            else:
                menu, name = item['effect'].split(':', 1)
                slot = live.Slot(self.project, menu, name)
                metas.append(('factory', None))
            for k, v in item.get('values', {}).items():
                slot.set(k, v)
            if item.get('ir') and slot.ir is not None:
                slot.set_ir(item['ir'])
            slot.enabled = item.get('enabled', True)
            slots.append(slot)
        with self.chain.lock:
            self.chain.slots[:] = slots
        for slot, (src, man) in zip(slots, metas):
            self._register(slot, src, man)
        self.set_gain('in', data.get('in_db', 0.0))
        self.set_gain('out', data.get('out_db', 0.0))
        self._bump('sessão carregada (%d efeitos)' % len(slots))


class Handler(BaseHTTPRequestHandler):
    session = None
    server_version = 'core'

    def log_message(self, fmt, *args):            # quiet: the terminal shows the audio status
        pass

    def _cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')

    def do_OPTIONS(self):                         # CORS preflight
        self.send_response(204)
        self._cors()
        self.send_header('Access-Control-Max-Age', '600')
        self.end_headers()

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        s = self.session
        if self.path in ('/', '/index.html'):
            with open(PAGE, 'rb') as f:
                return self._send(200, f.read(), 'text/html; charset=utf-8')
        if self.path == '/api/state':
            return self._send(200, s.state())
        if self.path == '/api/catalog':
            return self._send(200, s.catalog())
        if self.path == '/api/session':
            return self._send(200, s.export())
        if self.path == '/api/devices':
            try:
                return self._send(200, dict(devices=live.device_list(), current=s.audio()))
            except RuntimeError as ex:
                return self._send(500, {'error': str(ex)})
        if self.path == '/api/events':
            return self._events()
        self._send(404, {'error': 'not found'})

    def _events(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-store')
        self._cors()
        self.end_headers()
        try:
            while True:
                self.wfile.write(b'data: ' + json.dumps(self.session.status()).encode() + b'\n\n')
                self.wfile.flush()
                time.sleep(0.2)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self.headers.get('Content-Type', '').startswith('application/json'):
            return self._send(415, {'error': 'JSON only'})
        try:
            n = int(self.headers.get('Content-Length', 0))
            if n > 16 << 20:
                return self._send(413, {'error': 'request too large'})
            a = json.loads(self.rfile.read(n) or b'{}')
            s = self.session
            p = self.path
            r = None
            if p == '/api/param':
                r = s.set_param(a['uid'], a['name'], a['value'])
            elif p == '/api/enabled':
                s.set_enabled(a['uid'], a['on'])
            elif p == '/api/gain':
                s.set_gain(a['which'], a['db'])
            elif p == '/api/mute':
                s.set_mute(a['on'])
            elif p == '/api/audio':
                s.reconfigure(a)
            elif p == '/api/ir':
                r = s.set_ir(a['uid'], a['name'])
            elif p == '/api/ir/upload':
                r = s.upload_ir(a['name'], a['data'], a.get('uid'))
            elif p == '/api/reset':
                s.reset(a['uid'])
            elif p == '/api/reinit':
                s.reinit(a['uid'])
            elif p == '/api/remove':
                s.remove(a['uid'])
            elif p == '/api/move':
                s.move(a['uid'], a['delta'])
            elif p == '/api/add':
                if a.get('manifest'):
                    s.add_manifest(a['manifest'])
                else:
                    s.add_factory(a['menu'], a['effect'])
            elif p == '/api/session':
                s.load(a)
            else:
                return self._send(404, {'error': 'not found'})
            self._send(200, {'ok': True, 'result': r, 'version': s.version})
        except (KeyError, ValueError, TypeError, RuntimeError) as ex:
            self._send(400, {'error': str(ex.args[0] if ex.args else ex)})


def serve(session, port=8150, open_browser=True, host='127.0.0.1', out=print):
    Handler.session = session
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    url = 'http://%s:%d/' % ('localhost' if host in ('127.0.0.1', '0.0.0.0', '') else host, port)
    out('interface web em %s  (Ctrl+C para parar)' % url)
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return session
