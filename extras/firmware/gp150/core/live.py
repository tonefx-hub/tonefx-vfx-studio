"""Hear an effect while you play, before it goes to the pedal.

The effect runs as the very ARM binary that would be flashed, in the emulator (core.emu), fed
in real time from an audio interface - normally the GP-150 itself, which is a 6-in / 4-out USB
interface at 48 kHz, the DSP's own rate. The emulation costs roughly in proportion to the
effect's DSP cost; a 512-frame block (10.67 ms) of Tweedy + O-Phase + Lab Echo takes 4.3 ms and the
heaviest amp (UK 50JP) 6.5 ms on its own, measured with the CPU in power-saver.

    probe  - level of every input channel, to find the one that carries the dry guitar
    live   - guitar in -> effects -> out, knobs changed from the keyboard while you play
    render - the same chain over a WAV file, offline

Needs: pip install sounddevice (and the system's libportaudio2).
"""
import math
import os
import queue
import struct
import sys
import threading
import time
import wave

from . import emu
from .library import MENUS, menu_index

RATE = 48000
BLOCK = emu.BLOCK


def _sd():
    try:
        import sounddevice as sd
    except (ImportError, OSError) as ex:
        raise RuntimeError('sounddevice not available (%s): .local/venv/bin/pip install sounddevice' % ex)
    return sd


def find_device(name):
    """index of the first PortAudio device whose name contains `name` (or an int index)"""
    sd = _sd()
    if name is None:
        return None
    if str(name).isdigit():
        return int(name)
    for i, d in enumerate(sd.query_devices()):
        if str(name).lower() in d['name'].lower():
            return i
    raise ValueError('no audio device matching %r (see: gp live --devices)' % name)


def device_list():
    """[{name, inputs, outputs, rate}] - names are what find_device() matches (indices can change)"""
    sd = _sd()
    return [dict(name=d['name'], inputs=d['max_input_channels'], outputs=d['max_output_channels'],
                 rate=int(d['default_samplerate'])) for d in sd.query_devices()]


def devices():
    sd = _sd()
    out = []
    for i, d in enumerate(sd.query_devices()):
        out.append('%2d  %-40s in %-2d out %-2d  %d Hz' % (i, d['name'], d['max_input_channels'],
                                                       d['max_output_channels'], d['default_samplerate']))
    return out


# ---- the effect chain ------------------------------------------------------------------------

NS_MENU, CAB_MENU = 3, 6
IR_DIRS = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'irs')]


def ir_bank(project):
    """the CAB responses (factory + WAVs in irs/), built once per project"""
    b = getattr(project, '_ir_bank', None)
    if b is None:
        from . import cab
        b = project._ir_bank = cab.Bank(project.fw, IR_DIRS)
    return b


class Slot:
    def __init__(self, project, menu, name):
        m = menu_index(menu)
        if m == NS_MENU:
            raise ValueError('NS ClONE runs a NAM capture (.namb) kept on the pedal; not supported here yet')
        self.menu = m
        self.entry = e = project.library.find(m, name) if isinstance(name, str) else name
        self.emu = emu.ModuleEmu(e, project.window(m), project.app, measure=False)
        self.enabled = True
        self.ir = None
        if m == CAB_MENU:                     # the IR engine reads its response in Init
            self.bank = ir_bank(project)
            self.set_ir(self.bank.factory[0])
        else:
            self.emu.init()

    @property
    def label(self):
        return '%s/%s' % (MENUS[self.menu], self.entry.name)

    def set_ir(self, name):
        """CAB: pick a response by name (factory cabinet or WAV) and re-run Init with it"""
        from . import cab
        if self.menu != CAB_MENU:
            raise KeyError('%s has no IR' % self.label)
        for n in self.bank.items:
            if n.lower() == str(name).lower():
                name = n
                break
        cab.load(self.emu, self.bank.get(name))
        self.ir = name
        self.emu.init()
        return name

    def set(self, param, value):
        if param.lower() == 'ir':
            return 'IR', self.set_ir(value)
        for p in self.entry.params:
            if p.name.lower() == param.lower():
                v = min(max(float(value), p.min), p.max)
                self.emu.set(p.name, v)
                if self.menu == CAB_MENU and p.name == 'Precision':
                    self.emu.init()           # IR length (1024 / 2048) is fixed in Init
                return p.name, v
        raise KeyError('%s has no parameter %r (%s)' % (self.label, param, ', '.join(q.name for q in self.entry.params)))

    def describe(self):
        vals = {p.idx: v for p, v in zip(self.entry.params, [self.emu.slots[p.idx] for p in self.entry.params])}
        return '%s [%s]  %s%s' % (self.label, 'on' if self.enabled else 'BYPASS',
                                  'IR=%s  ' % self.ir if self.ir else '',
                                  '  '.join('%s=%g' % (p.name, vals[p.idx]) for p in self.entry.params))


class Chain:
    def __init__(self, slots, in_gain_db=0.0, out_gain_db=0.0):
        self.slots = slots
        self.in_gain = 10 ** (in_gain_db / 20)
        self.out_gain = 10 ** (out_gain_db / 20)
        self.muted = False
        self.lock = threading.Lock()

    def block(self, mono):
        """one 64-frame block of mono input -> (left, right)"""
        g = self.in_gain
        l = [v * g for v in mono]
        r = l
        with self.lock:
            for s in self.slots:
                l, r = s.emu.process(l, r, enabled=s.enabled)
        g = 0.0 if self.muted else self.out_gain              # muted: the chain keeps running
        return [v * g for v in l], [v * g for v in r]

    def block_raw(self, inter):
        """one 64-frame block as interleaved float32 bytes (already scaled by in_gain) -> bytes,
        before out_gain"""
        with self.lock:
            for s in self.slots:
                inter = s.emu.process_raw(inter, enabled=s.enabled)
        return inter

    def run_raw(self, raw):
        """a whole callback (any multiple of 64 frames, interleaved float32 bytes) -> bytes; the
        real-time path. With several effects it runs them as a pipeline, one thread per effect:
        effect j works on 64-frame piece k while effect j-1 is already on piece k+1. The emulator
        releases the GIL, so the effects run on separate cores, and no latency is added because
        the whole callback still finishes before it returns. One effect alone (or a CAB at
        Precision 1, the heaviest) is not split: its time per piece is the floor."""
        step = 8 * BLOCK
        pieces = [raw[o:o + step] for o in range(0, len(raw), step)]
        with self.lock:
            slots = tuple(self.slots)
            if len(slots) < 2 or len(pieces) < 2 or not self.parallel:
                out = []
                for x in pieces:
                    for sl in slots:
                        x = sl.emu.process_raw(x, enabled=sl.enabled)
                    out.append(x)
                return b''.join(out)
            pool = self._pool(len(slots))
            for k, x in enumerate(pieces):
                pool[0].put((k, x, slots, 0))
            out = [None] * len(pieces)
            for _ in pieces:
                k, x = self._done.get()
                if isinstance(x, BaseException):
                    while not self._done.empty():          # drain what the other stages still send
                        self._done.get()
                    raise x
                out[k] = x
            return b''.join(out)

    parallel = True

    def _pool(self, n):
        qs = getattr(self, '_queues', None)
        if qs is None:
            qs = self._queues = []
            self._done = queue.SimpleQueue()
        while len(qs) < n:
            q = queue.SimpleQueue()
            qs.append(q)
            threading.Thread(target=self._stage, args=(len(qs) - 1, q), daemon=True,
                             name='core-stage%d' % len(qs)).start()
        return qs

    def _stage(self, j, q):
        qs, done = self._queues, self._done
        while True:
            k, x, slots, _ = q.get()
            if not isinstance(x, BaseException):
                try:
                    sl = slots[j]
                    x = sl.emu.process_raw(x, enabled=sl.enabled)
                except BaseException as ex:          # passed down the pipe to the callback
                    x = ex
            if j + 1 < len(slots):
                qs[j + 1].put((k, x, slots, j + 1))
            else:
                done.put((k, x))

    def find(self, key):
        """slot by position (1-based), menu name or effect name; default: the only one"""
        if key is None:
            if len(self.slots) == 1:
                return self.slots[0]
            raise KeyError('several effects in the chain: prefix with its number, e.g. 2:Mix=40')
        if key.isdigit() and 1 <= int(key) <= len(self.slots):
            return self.slots[int(key) - 1]
        for s in self.slots:
            if key.lower() in (MENUS[s.menu].lower(), s.entry.name.lower()):
                return s
        raise KeyError('no effect %r in the chain' % key)


def build_chain(project, specs, fx_manifests=(), in_gain=0.0, out_gain=0.0, log=print, allow_empty=False):
    """specs: ["MENU:Effect", ...]; fx_manifests: C effects (sdk manifests) built on the fly"""
    slots = []
    for spec in specs:
        if ':' not in spec:
            raise ValueError('effect %r: write it as MENU:Effect, e.g. DLY:Pure' % spec)
        menu, name = spec.split(':', 1)
        slots.append(Slot(project, menu, name))
    if fx_manifests:
        from . import sdk
        for mpath in fx_manifests:
            m, e, rep = sdk.build(mpath, project, log=lambda s: None)
            log('built %s/%s from %s (cost %d)' % (MENUS[m], e.name, mpath, e.cost))
            slot = Slot(project, m, e)
            slot.manifest = __import__('os').path.abspath(mpath)
            slots.append(slot)
    if not slots and not allow_empty:
        raise ValueError('nothing to play: give MENU:Effect and/or --fx manifest.json')
    return Chain(slots, in_gain, out_gain)


# ---- command handling while playing ----------------------------------------------------------

HELP = """  Param=valor        muda um knob (ex.: Mix=40)        2:Time=500   no 2º efeito da cadeia
  bypass [n] / on [n] desliga / liga um efeito          show         valores atuais
  in=+6 / out=-3     ganho de entrada / saída em dB     q            sair
  IR=Bog 4x12        CAB: troca a IR (gabinete de fábrica ou WAV em irs/)"""


def command(chain, line):
    line = line.strip()
    if not line:
        return None
    if line in ('q', 'quit', 'sair', 'exit'):
        return 'quit'
    if line in ('?', 'h', 'help', 'ajuda'):
        return HELP
    if line in ('show', 's'):
        return '\n'.join('  %d. %s' % (i + 1, s.describe()) for i, s in enumerate(chain.slots))
    w = line.split()
    if w[0] in ('bypass', 'on', 'off'):
        s = chain.find(w[1] if len(w) > 1 else None)
        s.enabled = w[0] == 'on'
        return '  %s %s' % (s.label, 'ligado' if s.enabled else 'em bypass')
    if '=' in line:
        k, v = line.split('=', 1)
        k, v = k.strip(), v.strip()
        if k in ('in', 'out'):
            g = 10 ** (float(v) / 20)
            if k == 'in':
                chain.in_gain = g
            else:
                chain.out_gain = g
            return '  ganho de %s = %+.1f dB' % ('entrada' if k == 'in' else 'saída', float(v))
        key = None
        if ':' in k:
            key, k = k.split(':', 1)
        s = chain.find(key)
        with chain.lock:
            name, val = s.set(k, v)
        return '  %s: %s = %s' % (s.label, name, val if isinstance(val, str) else '%g' % val)
    return '  ? não entendi %r (digite ? para ajuda)' % line


# ---- probe ------------------------------------------------------------------------------------

def probe(device='GP-150', seconds=15.0, channels=None, out=sys.stdout):
    sd = _sd()
    dev = find_device(device)
    info = sd.query_devices(dev)
    ch = channels or info['max_input_channels']
    peak = [0.0] * ch
    acc = [0.0] * ch
    cnt = [0]
    lock = threading.Lock()

    def cb(indata, frames, t, status):
        with lock:
            for c in range(ch):
                col = indata[:, c]
                acc[c] += float((col * col).sum())
                peak[c] = max(peak[c], float(abs(col).max()))
            cnt[0] += frames

    out.write('%s: %d canais de entrada. Toque a guitarra; Ctrl+C para parar.\n' % (info['name'], ch))
    with sd.InputStream(device=dev, channels=ch, samplerate=RATE, dtype='float32', blocksize=1024, callback=cb):
        t0 = time.time()
        best = [-120.0] * ch
        try:
            while time.time() - t0 < seconds:
                time.sleep(0.25)
                with lock:
                    n = max(cnt[0], 1)
                    rms = [math.sqrt(a / n) for a in acc]
                    for c in range(ch):
                        acc[c] = 0.0
                    cnt[0] = 0
                db = [20 * math.log10(max(r, 1e-6)) for r in rms]
                best = [max(b, d) for b, d in zip(best, db)]
                bars = '  '.join('%d:%s%5.1f' % (c + 1, '#' * int(max(0, (d + 60) / 6)) + '.' * (10 - int(max(0, (d + 60) / 6))), d)
                                 for c, d in enumerate(db))
                out.write('\r' + bars)
                out.flush()
        except KeyboardInterrupt:
            pass
    out.write('\n\npico de cada canal (dBFS): %s\n' % '  '.join('%d: %.1f' % (c + 1, 20 * math.log10(max(p, 1e-6)))
                                                       for c, p in enumerate(peak)))
    return peak


# ---- live --------------------------------------------------------------------------------------

class Engine:
    """The audio side of live mode: input channel -> chain -> output, in real time.

    Duplex on `device` (same clock in and out) unless out_device is a different device, in which
    case the output goes through a small FIFO and clock drift is absorbed by dropping/padding.
    Used by the terminal (`live`) and by the web interface (core.web)."""

    def __init__(self, chain, device='GP-150', in_ch=2, out_chs=(1, 2), out_device=None, blocksize=512):
        sd = _sd()
        self.chain = chain
        self.config = dict(device=device, in_ch=in_ch, out_chs=list(out_chs), out_device=out_device,
                           blocksize=blocksize)
        self.in_ch, self.out_chs, self.blocksize = in_ch, tuple(out_chs), blocksize
        self.dev = find_device(device)
        self.odev = find_device(out_device) if out_device else self.dev
        self.dinfo = sd.query_devices(self.dev)
        self.oinfo = sd.query_devices(self.odev)
        self.n_in = self.dinfo['max_input_channels']
        self.n_out = self.dinfo['max_output_channels'] if self.odev == self.dev else max(2, max(out_chs))
        if max(out_chs) > self.oinfo['max_output_channels']:
            raise ValueError('output channels %s: %s has %d' % (out_chs, self.oinfo['name'],
                                                                 self.oinfo['max_output_channels']))
        if not 1 <= in_ch <= self.n_in:
            raise ValueError('input channel %d: %s has %d' % (in_ch, self.dinfo['name'], self.n_in))
        if blocksize % BLOCK:
            raise ValueError('blocksize must be a multiple of %d' % BLOCK)
        self.stats = dict(blocks=0, worst=0.0, xruns=0, err=None, clip=0, peak_in=0.0, peak_out=0.0)
        self.budget_ms = blocksize / RATE * 1000
        self.streams = []
        self.latency = None
        self._fifo = queue.Queue(maxsize=8)
        self._gc_was = None

    @property
    def description(self):
        return 'entrada: %s, canal %d   saída: %s, canais %d/%d   bloco %d (%.1f ms)' % (
            self.dinfo['name'], self.in_ch, self.oinfo['name'], self.out_chs[0], self.out_chs[1],
            self.blocksize, self.budget_ms)

    def _run(self, indata, frames):
        np = _np()
        st = self.stats
        t = time.perf_counter()
        mono = indata[:, self.in_ch - 1]
        ch = self.chain
        inter = np.empty((frames, 2), dtype='<f4')
        inter[:, 0] = mono
        inter[:, 1] = mono
        inter *= ch.in_gain
        raw = inter.tobytes()
        out = ch.run_raw(raw)
        res = np.frombuffer(out, dtype='<f4').reshape(frames, 2) * (0.0 if ch.muted else ch.out_gain)
        L, R = res[:, 0], res[:, 1]
        st['worst'] = max(st['worst'], (time.perf_counter() - t) * 1000)
        st['blocks'] += frames // BLOCK
        pin = float(abs(mono).max())
        pout = max(float(abs(L).max()), float(abs(R).max()))
        st['peak_in'] = max(st['peak_in'], pin)
        st['peak_out'] = max(st['peak_out'], pout)
        if pout > 1.0:
            st['clip'] += 1
        return np.clip(L, -1, 1), np.clip(R, -1, 1)

    def _duplex_cb(self, indata, outdata, frames, t, status):
        if status:
            self.stats['xruns'] += 1
        outdata.fill(0)
        if self.stats['err']:
            return
        try:
            L, R = self._run(indata, frames)
            outdata[:, self.out_chs[0] - 1] = L
            outdata[:, self.out_chs[1] - 1] = R
        except Exception as ex:                            # keep the stream alive, report once
            self.stats['err'] = repr(ex)

    def _in_cb(self, indata, frames, t, status):
        if status:
            self.stats['xruns'] += 1
        if self.stats['err']:
            return
        try:
            L, R = self._run(indata, frames)
            try:
                self._fifo.put_nowait(_np().stack([L, R], axis=1))
            except queue.Full:
                self.stats['xruns'] += 1
        except Exception as ex:
            self.stats['err'] = repr(ex)

    def _out_cb(self, outdata, frames, t, status):
        outdata.fill(0)
        try:
            buf = self._fifo.get_nowait()
            outdata[:len(buf), self.out_chs[0] - 1] = buf[:, 0]
            outdata[:len(buf), self.out_chs[1] - 1] = buf[:, 1]
        except queue.Empty:
            pass

    def start(self):
        sd = _sd()
        kw = dict(samplerate=RATE, dtype='float32', blocksize=self.blocksize, latency='low')
        if self.odev == self.dev:
            self.streams = [sd.Stream(device=(self.dev, self.dev), channels=(self.n_in, self.n_out),
                                      callback=self._duplex_cb, **kw)]
        else:
            self.streams = [sd.InputStream(device=self.dev, channels=self.n_in, callback=self._in_cb, **kw),
                            sd.OutputStream(device=self.odev, channels=self.n_out, callback=self._out_cb, **kw)]
        # Python's cyclic garbage collector is what overruns the audio deadline: with it on, the worst
        # 256-frame callback measured 6.2 ms against a 5.3 ms budget; with it off, 1.6 ms. Reference
        # counting still frees everything the processing allocates, so it stays off while playing.
        import gc
        gc.collect()
        gc.freeze()
        self._gc_was = gc.isenabled()
        gc.disable()
        for s in self.streams:
            s.start()
        lat = self.streams[0].latency
        self.latency = tuple(x * 1000 for x in lat) if isinstance(lat, tuple) else (lat * 1000,)

    def stop(self):
        import gc
        for s in self.streams:
            s.stop()
            s.close()
        self.streams = []
        if self._gc_was is not None:
            gc.unfreeze()
            if self._gc_was:
                gc.enable()
            self._gc_was = None

    def take_stats(self):
        """snapshot for a status display; resets the per-period worst time and peaks"""
        st = self.stats
        snap = dict(st, budget=self.budget_ms)
        st['worst'] = 0.0
        st['peak_in'] = 0.0
        st['peak_out'] = 0.0
        return snap


def live(chain, device='GP-150', in_ch=2, out_chs=(1, 2), out_device=None, blocksize=512, out=sys.stdout,
         stdin=sys.stdin):
    """terminal live mode: knobs typed while playing"""
    eng = Engine(chain, device, in_ch, out_chs, out_device, blocksize)
    out.write('cadeia: %s\n' % '  ->  '.join(s.label for s in chain.slots))
    out.write(eng.description + '\n')
    out.write(HELP + '\n')
    eng.start()
    out.write('latência do stream: %s ms\n' % ' / '.join('%.1f' % x for x in eng.latency))
    stop = threading.Event()

    def status_line():
        while not stop.wait(2.0):
            s = eng.take_stats()
            if s['err']:
                out.write('\n  ERRO no processamento: %s\n' % s['err'])
                stop.set()
                break
            out.write('\r  [CPU do emulador: pior bloco %.2f / %.2f ms   falhas de áudio %d   clip %d]   ' % (
                s['worst'], s['budget'], s['xruns'], s['clip']))
            out.flush()

    th = threading.Thread(target=status_line, daemon=True)
    th.start()
    try:
        while not stop.is_set():
            line = stdin.readline()
            if not line:
                break
            try:
                r = command(chain, line)
            except (KeyError, ValueError) as ex:
                r = '  %s' % (ex.args[0] if ex.args else ex)
            if r == 'quit':
                break
            if r:
                out.write(r + '\n')
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        eng.stop()
    out.write('\nfim. falhas de áudio: %d\n' % eng.stats['xruns'])
    return eng.stats


def _np():
    import numpy
    return numpy


# ---- CPU power profile -------------------------------------------------------------------------
# Measured on this machine (intel_pstate, power-profiles-daemon 0.21): the same 256-frame chain
# takes 1.4 ms when the CPU runs flat out, but 4.2 ms when it idles between audio callbacks under the
# power-saver profile, which overruns the 5.3 ms deadline once the stream's own work is added. The
# performance profile brings it back to 1.5 ms. `powerprofilesctl launch` restored "balanced" instead
# of the profile that was set before, so this records the profile and puts that exact one back.

def power_profile():
    import subprocess
    try:
        r = subprocess.run(['powerprofilesctl', 'get'], capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def set_power_profile(name):
    import subprocess
    try:
        return subprocess.run(['powerprofilesctl', 'set', name], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class PerformanceProfile:
    """with PerformanceProfile(enable): ... - performance while inside, the previous profile after"""

    def __init__(self, enable, out=sys.stdout):
        self.enable, self.out, self.before = enable, out, None

    def __enter__(self):
        cur = power_profile()
        if not self.enable:
            if cur == 'power-saver':
                self.out.write('aviso: perfil de energia "power-saver" - a CPU desacelera entre os blocos e o áudio '
                               'pode falhar; use --perf\n')
            return self
        if cur and cur != 'performance':
            if set_power_profile('performance'):
                self.before = cur
                self.out.write('perfil de energia: %s -> performance (volta a %s ao sair)\n' % (cur, cur))
            else:
                self.out.write('aviso: não consegui mudar o perfil de energia para performance\n')
        return self

    def __exit__(self, *exc):
        if self.before:
            ok = set_power_profile(self.before)
            self.out.write('perfil de energia restaurado: %s%s\n' % (self.before, '' if ok else ' (FALHOU: '
                           'rode  powerprofilesctl set %s)' % self.before))
        return False


# ---- render (offline) --------------------------------------------------------------------------

def read_wav(path):
    with wave.open(path, 'rb') as w:
        ch, sw, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sr != RATE:
        raise ValueError('%s is %d Hz; the GP-150 runs at 48000 - resample it first' % (path, sr))
    if sw == 2:
        vals = struct.unpack('<%dh' % (len(raw) // 2), raw)
        scale = 32768.0
    elif sw == 3:
        vals = [int.from_bytes(raw[i:i + 3], 'little', signed=True) for i in range(0, len(raw), 3)]
        scale = 8388608.0
    elif sw == 4:
        vals = struct.unpack('<%di' % (len(raw) // 4), raw)
        scale = 2147483648.0
    else:
        raise ValueError('unsupported WAV sample width %d' % sw)
    return [vals[i] / scale for i in range(0, len(vals), ch)]           # first channel


def write_wav(path, left, right):
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        frames = bytearray()
        for a, b in zip(left, right):
            frames += struct.pack('<hh', int(max(-1, min(1, a)) * 32767), int(max(-1, min(1, b)) * 32767))
        w.writeframes(bytes(frames))


def render(chain, wav_in, wav_out, tail_s=2.0, log=print):
    x = read_wav(wav_in)
    x += [0.0] * int(tail_s * RATE)
    x += [0.0] * (-len(x) % BLOCK)
    L, R = [], []
    t = time.perf_counter()
    for o in range(0, len(x), BLOCK):
        l, r = chain.block(x[o:o + BLOCK])
        L += l
        R += r
    write_wav(wav_out, L, R)
    dt = time.perf_counter() - t
    log('%s -> %s: %.1f s de áudio em %.1f s (%.0fx tempo real)' % (wav_in, wav_out, len(x) / RATE, dt,
                                                                    len(x) / RATE / dt))
