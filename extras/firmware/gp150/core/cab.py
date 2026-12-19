"""Impulse responses for the CAB IR engine (menu 6), so it can run in the emulator.

Section `e` of the firmware is the cabinet bank: a table of 0x48-byte records from 0x58
(u16 index, u16, u32 model id, name[16], ...; record 0 "None" sits in the header) and, from 0x1000,
one 0x2000-byte slot per record: up to 2048 samples, int32 holding 24-bit values (scale 2^-23),
padded with 0xFF. Slot k belongs to record k (slot 0 = None is silence). The factory responses
are peak-normalised to about 1.0. Records 36-55 are "User IR 1..20": their data lives in the
pedal's user flash, not in the firmware, so they are not offered here.

The engine's Init takes, in place of &beat_ms, a pointer to a word P; P = 0x5A5A5A5A means "no IR",
otherwise it reads the response from P[1] on - 1024 samples with Precision 0, 2048 with Precision 1
(measured in the emulator: an impulse comes out as the slot's own response, correlation 0.996 at
lag 0). The IR is only read in Init, so changing it or Precision means calling Init again.
"""
import os
import struct

TABLE, REC, DATA, SLOT = 0x58, 0x48, 0x1000, 0x2000
SAMPLES = SLOT // 4
NO_IR = 0x5A5A5A5A
# where the emulator keeps the pointer word and the response: free SDRAM above every menu window
BASE = 0x83E00000
RATE = 48000


def factory(fw):
    """[(name, category, int24 samples as bytes)] for the firmware's own cabinets, in pedal order"""
    d = fw.data('e')
    out = []
    for k in range(1, 64):
        off = TABLE + (k - 1) * REC
        if off + REC > DATA:
            break
        idx, = struct.unpack_from('<H', d, off)
        name = d[off + 8:off + 24].split(b'\0')[0].decode('latin1')
        if idx != k or not name or name.startswith('User IR'):
            break
        cat = d[off + 24:off + 34].split(b'\0')[0].decode('gbk', 'replace').strip()   # GBK: 12” (inches)
        out.append((name, cat, bytes(d[DATA + k * SLOT:DATA + (k + 1) * SLOT])))
    return out


def _np():
    import numpy
    return numpy


def read_wav(blob):
    """mono float samples and rate from a WAV file's bytes: PCM 16/24/32-bit or float32/64"""
    np = _np()
    if blob[:4] != b'RIFF' or blob[8:12] != b'WAVE':
        raise ValueError('not a WAV file')
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(blob):
        cid, size = blob[pos:pos + 4], struct.unpack_from('<I', blob, pos + 4)[0]
        body = blob[pos + 8:pos + 8 + size]
        if cid == b'fmt ':
            fmt = struct.unpack_from('<HHIIHH', body)
            if fmt[0] == 0xFFFE and len(body) >= 26:          # WAVE_FORMAT_EXTENSIBLE: real tag in the GUID
                fmt = (struct.unpack_from('<H', body, 24)[0],) + fmt[1:]
        elif cid == b'data':
            data = body
        pos += 8 + size + (size & 1)
    if not fmt or data is None:
        raise ValueError('WAV without fmt/data chunks')
    tag, ch, rate, _, _, bits = fmt
    if tag == 1 and bits == 16:
        x = np.frombuffer(data[:len(data) // 2 * 2], '<i2') / 32768.0
    elif tag == 1 and bits == 24:
        b = np.frombuffer(data[:len(data) // 3 * 3], np.uint8).reshape(-1, 3).astype(np.int32)
        x = ((b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)) << 8 >> 8) / 8388608.0
    elif tag == 1 and bits == 32:
        x = np.frombuffer(data[:len(data) // 4 * 4], '<i4') / 2147483648.0
    elif tag == 3 and bits in (32, 64):
        x = np.frombuffer(data[:len(data) // (bits // 8) * (bits // 8)], '<f%d' % (bits // 8)).astype(float)
    else:
        raise ValueError('unsupported WAV format (tag %d, %d bits)' % (tag, bits))
    x = x[:len(x) // ch * ch].reshape(-1, ch)[:, 0]          # first channel
    return x, rate


def from_wav(blob):
    """a WAV impulse response -> the engine's slot format (2048 int24 samples, peak 1.0, 48 kHz)"""
    np = _np()
    x, rate = read_wav(blob)
    if not len(x):
        raise ValueError('empty WAV')
    if rate != RATE:                                       # band-limited resample (FFT)
        n = int(round(len(x) * RATE / rate))
        X = np.fft.rfft(x)
        Y = np.zeros(n // 2 + 1, complex)
        k = min(len(X), len(Y))
        Y[:k] = X[:k]
        x = np.fft.irfft(Y, n) * n / len(x)
    x = x[:SAMPLES]
    peak = float(np.max(np.abs(x)))
    if peak < 1e-6:
        raise ValueError('silent WAV')
    x = x / peak * 0.99
    out = np.full(SAMPLES, -1, np.int32)                   # what an erased slot reads as (0xFFFFFFFF)
    out[:len(x)] = np.round(x * 8388607).astype(np.int32)
    return out.astype('<i4').tobytes()


def load(emu, samples):
    """give a CAB engine (core.emu.ModuleEmu) its response; None = no IR. Call init() after."""
    if samples is None:
        emu.uc.mem_write(BASE, struct.pack('<I', NO_IR))
    else:
        emu.uc.mem_write(BASE, struct.pack('<I', BASE + 0x100 - 4))     # P[1] = first sample
        emu.uc.mem_write(BASE + 0x100, samples[:SLOT].ljust(SLOT, b'\xff'))
    emu.init_arg = BASE


class Bank:
    """factory cabinets plus WAV responses (from irs/ and the ones uploaded through the page)"""

    def __init__(self, fw, dirs=()):
        self.items = {}                                    # name -> (category, samples)
        for name, cat, s in factory(fw):
            self.items[name] = (cat, s)
        self.factory = list(self.items)
        self.dirs = [d for d in dirs if d]
        self.rescan()

    def rescan(self):
        for d in self.dirs:
            if not os.path.isdir(d):
                continue
            for f in sorted(os.listdir(d)):
                if f.lower().endswith('.wav') and f not in self.items:
                    try:
                        with open(os.path.join(d, f), 'rb') as fh:
                            self.items[f] = ('WAV', from_wav(fh.read()))
                    except (OSError, ValueError):
                        pass

    def add(self, name, blob):
        name = os.path.basename(name) or 'ir.wav'
        if not name.lower().endswith('.wav'):
            name += '.wav'
        samples = from_wav(blob)
        if self.dirs:
            os.makedirs(self.dirs[0], exist_ok=True)
            with open(os.path.join(self.dirs[0], name), 'wb') as fh:
                fh.write(blob)
        self.items[name] = ('WAV', samples)
        return name

    def get(self, name):
        if name not in self.items:
            raise KeyError('no IR %r' % name)
        return self.items[name][1]

    def names(self):
        return [dict(name=n, category=c) for n, (c, _) in self.items.items()]
