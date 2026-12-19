"""Drive the pedal like its editor does and listen to it over USB: the base of the hardware tests.

Control: the editor protocol over the raw MIDI node, as reverse-engineered for the webapp
(webapp_valeton/reverse_valeton/Valeton_MIDI_Protocol_Map.md, validated on the pedal there):

    F0 7F [FCRC] [TOTAL lo hi] [OFF lo hi] [SEQ] [CHUNK] <struct, each byte as 2 nibbles> F7
    struct: 01 [crc8(struct[4:])] [u16 len-4] [mode] [class = tag >> 12] [tag u16] [tag u16] [u16 size] payload
    CRC-8 poly 0x31 (MSB first, init 0); FCRC = crc8(msg[3:-1]) & 0x7F, computed last.

    0x3011  preset: u16 index | u8 op (0 select, 1 read; index 0xFFFF = the active one); mode 3
    0x3031  module on/off: slot | state | 0 0
    0x3032  effect of a slot: fxid u32 LE | slot | 0 0 0          (the app looks the id up in the slot's list)
    0x3033  parameter: fxid u32 BE | value (float32, low half zeroed) | slot | algId | 0 0

The pedal answers every command with a 10-byte ACK and pushes objects (the preset dump, reports) in chunks
([8] >= 1, [3][4] = object size, [5][6] = offset); the host MUST ack each object or the pedal sends it again.
Commands change the preset in RAM only; nothing here saves (0x1020 is never sent).

Audio: the pedal is a 6-in / 4-out USB interface at 48 kHz. Output channel 2 is the re-amp input, it goes through
the chain; inputs 0 and 3 are the processed left and right (inputs 4/5 also carry outputs 0/1 straight back).
Checked on 2026-11-13: a 440 Hz tone on output 2 comes back saturated by the factory preset's amp.
"""
import errno
import os
import select
import struct
import time

from .flash import pedal_rawmidi

TAG_PRESET, TAG_ENABLE, TAG_EFFECT, TAG_PARAM = 0x3011, 0x3031, 0x3032, 0x3033
ACTIVE = 0xFFFF
SLOTS = ['PRE', 'WAH', 'DST', 'NS', 'AMP', 'NR', 'CAB', 'EQ', 'MOD', 'DLY', 'RVB', 'VOL']
NONE = 0x06000003
RATE = 48000
REAMP_OUT, OUT_L, OUT_R = 2, 0, 3


def crc8(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x31) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def make_struct(tag, payload, mode=0, size=None):
    st = bytearray(12 + len(payload))
    st[0] = 1
    st[4] = mode
    st[5] = tag >> 12
    struct.pack_into('<HHH', st, 6, tag, tag, len(st) - 8 if size is None else size)
    st[12:] = payload
    struct.pack_into('<H', st, 2, len(st) - 4)
    st[1] = crc8(st[4:])
    return bytes(st)


def to_midi(st, seq):
    m = bytearray([0xF0, 0x7F, 0, len(st) & 0x7F, len(st) >> 7, 0, 0, seq & 0x7F, 0])
    for b in st:
        m += bytes([b >> 4, b & 0xF])
    m.append(0xF7)
    m[2] = crc8(m[3:-1]) & 0x7F
    return bytes(m)


def bfloat(v):
    return b'\0\0' + struct.pack('<f', float(v))[2:]


class PedalError(Exception):
    pass


class Pedal:
    """one raw MIDI connection to the pedal in normal mode"""

    def __init__(self, path=None, log=None):
        path = path or pedal_rawmidi()
        if not path:
            raise PedalError('pedal not found (no GP-150 raw MIDI device)')
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except OSError as e:
            if e.errno == errno.EBUSY:
                from .flash import midi_owner
                raise PedalError('%s is busy, held by %s: close that program (a browser tab with the editor / Web MIDI, the Valeton Suite)' % (path, midi_owner(path) or 'another program')) from e
            raise
        self.rx = bytearray()
        self.seq = 0x10
        self.acks = set()
        self.objects = []                 # complete objects from the pedal: (seq, struct bytes)
        self.parts = {}                   # seq -> (bytearray, filled count)
        self.log = log
        self.handshake()

    def handshake(self):
        """the official software's first message over USB (protocol map 13.6, the 'OFF' field carries 01 03):
        without it the pedal acks read requests but never sends the object"""
        m = bytearray([0xF0, 0x7F, 0, 0, 0, 0x01, 0x03, 0, 0, 0xF7])
        m[2] = crc8(m[3:-1]) & 0x7F
        self._send(bytes(m))
        self.pump(0.5)

    def close(self):
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # ---- transport ------------------------------------------------------------------------------------
    def _send(self, msg):
        if self.log:
            self.log('> ' + msg.hex(' '))
        os.write(self.fd, msg)

    def _message(self, m):
        if len(m) < 10 or m[1] != 0x7F:
            return
        total, off, seq, chunk = m[3] | m[4] << 7, m[5] | m[6] << 7, m[7], m[8]
        nib = m[9:-1]
        data = bytes((nib[i] & 0xF) << 4 | (nib[i + 1] & 0xF) for i in range(0, len(nib) - 1, 2))
        if chunk == 0:                    # an ACK of one of our commands (or a host-style message)
            if not data:
                self.acks.add(seq)
            return
        buf, got = self.parts.get(seq, (bytearray(total), 0))
        if len(buf) != total:
            buf, got = bytearray(total), 0
        buf[off:off + len(data)] = data
        got += len(data)
        if got >= total:
            self.parts.pop(seq, None)
            self.objects.append((seq, bytes(buf)))
            self._send(to_midi(b'', seq))  # ack the object, or it comes again
        else:
            self.parts[seq] = (buf, got)

    def pump(self, timeout=0.05):
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            r, _, _ = select.select([self.fd], [], [], max(0.0, left))
            if r:
                try:
                    self.rx += os.read(self.fd, 4096)
                except BlockingIOError:
                    pass
                while True:
                    s = self.rx.find(0xF0)
                    if s < 0:
                        self.rx.clear()
                        break
                    e = self.rx.find(0xF7, s)
                    if e < 0:
                        del self.rx[:s]
                        break
                    self._message(bytes(self.rx[s:e + 1]))
                    del self.rx[:e + 1]
            elif left <= 0:
                return

    def command(self, st, timeout=2.0):
        """send one struct, wait for its ACK; returns the round trip in seconds"""
        self.seq = (self.seq + 1) & 0x7F
        seq = self.seq
        t = time.monotonic()
        self._send(to_midi(st, seq))
        while seq not in self.acks:
            if time.monotonic() - t > timeout:
                raise PedalError('no ACK for %s (seq %#x)' % (st[6:8][::-1].hex(), seq))
            self.pump(0.02)
        self.acks.discard(seq)
        return time.monotonic() - t

    def settle(self, seconds=0.3):
        """take what the pedal pushes after a change (reports, dumps), acking it"""
        self.pump(seconds)

    # ---- the editor's commands ---------------------------------------------------------------------------
    def select_preset(self, number):
        """number 1..200"""
        dt = self.command(make_struct(TAG_PRESET, struct.pack('<H', number - 1) + b'\0', mode=3, size=2))
        self.settle(1.0)
        return dt

    def enable(self, slot, on):
        return self.command(make_struct(TAG_ENABLE, bytes([slot, 1 if on else 0, 0, 0])))

    def effect(self, slot, fxid):
        return self.command(make_struct(TAG_EFFECT, struct.pack('<I', fxid) + bytes([slot, 0, 0, 0])))

    def param(self, slot, fxid, alg, value):
        return self.command(make_struct(TAG_PARAM, struct.pack('>I', fxid) + bfloat(value) +
                                        bytes([slot, alg, 0, 0])))

    def read_preset(self, timeout=3.0):
        """the active preset as the pedal holds it in RAM: {'index', 'name', 'chain', 'modules': [{'enabled',
        'fxid', 'params'}] * 12}"""
        # the warm-up query of the 0x1070 object (protocol map 13.7): over USB, without it the 0x3011 read gets
        # its ACK and the dump never comes (the webapp's sendValetonWarmupQuery). Its value is not used.
        self.objects.clear()
        self.command(make_struct(0x1070, b'', mode=3, size=2))
        self.pump(0.3)
        self.objects.clear()
        self.command(make_struct(TAG_PRESET, struct.pack('<H', ACTIVE) + b'\x01', mode=3, size=2))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for seq, st in self.objects:
                if len(st) > 0x200 and struct.unpack_from('<H', st, 6)[0] == TAG_PRESET:
                    return parse_preset(st)
            self.pump(0.05)
        raise PedalError('no preset dump within %.1f s' % timeout)


    def vfx_entry(self, menu, index, timeout=2.0):
        """VFX (command 0x1001): effect `index` of the list of `menu` as the pedal holds it -> fw_vfx.listext.parse_entry_reply
        ({'menu', 'guest', 'index', 'count'} and, with an effect, 'id', 'name', 'category', 'cost', 'params'). Needs the vfx-slots image."""
        from fw_vfx.listext import BLOCK_OF, CMD_ENTRY, parse_entry_reply
        if not getattr(self, '_warm', False):                   # like every query: the pedal answers only after the 0x1070 warm-up
            self.command(make_struct(0x1070, b'', mode=3, size=2))
            self.pump(0.3)
            self._warm = True
        self.objects.clear()
        args = struct.pack('<BBH', BLOCK_OF[menu], 0, index)
        self.command(make_struct(CMD_ENTRY, args, mode=3, size=len(args)))    # size: the arguments, which the firmware checks
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for seq, st in self.objects:
                if len(st) >= 20 and struct.unpack_from('<H', st, 6)[0] == CMD_ENTRY:
                    return parse_entry_reply(st[12:])
            self.pump(0.02)
        raise PedalError('no 0x1001 reply within %.1f s (is the vfx-slots image in the pedal?)' % timeout)

    def vfx_restart(self, timeout=2.0):
        """VFX (command 0x1002): restart the pedal, so that the lists are built again; unsaved preset changes are lost. Raises PedalError
        without the reply (an image without the command): then the pedal has to be turned off and on by hand. Close this connection after it."""
        from fw_vfx.listext import CMD_RESTART, RESTART_KEY
        self.command(make_struct(0x1070, b'', mode=3, size=2))     # the reply needs the warm-up
        self.pump(0.3)
        self.objects.clear()
        self.command(make_struct(CMD_RESTART, RESTART_KEY, mode=0, size=len(RESTART_KEY)))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for seq, st in self.objects:
                if len(st) >= 14 and struct.unpack_from('<H', st, 6)[0] == CMD_RESTART:
                    return
            self.pump(0.02)
        raise PedalError('no 0x1002 reply within %.1f s (an image without the restart command?): turn the pedal off and on' % timeout)

    def vfx_guests(self, menus=None):
        """every installed effect of the lists: [entry dicts], read with vfx_entry (they are after the factory ones)"""
        from fw_vfx.listext import BLOCKS
        out = []
        for m in menus if menus is not None else BLOCKS:
            first = self.vfx_entry(m, 0)
            for i in range(first['count'] - 1, -1, -1):        # from the end: the installed ones are the last
                e = first if i == 0 else self.vfx_entry(m, i)
                if not e.get('guest'):
                    break
                out.append(e)
        return sorted(out, key=lambda e: (e['menu'], e['index']))


def canary(st):
    """the diagnostic image's SDRAM canary (chain.py, recipe "canary"), from knobs 11..14 of the VOL slot of a
    read_preset() result: {'bad': changed words in the free ranges, 'first': index + 1 of the first, 'beat': number of
    preset loads since the arm, 'control': changed words in the range the app is known to write}"""
    k = st['modules'][11]['params']
    return {'control': int(round(k[11])), 'beat': int(round(k[12])), 'first': int(round(k[13])),
            'bad': int(round(k[14]))}


def _tlvs(buf, p, end):
    while p + 4 <= end:
        tag, ln = struct.unpack_from('<HH', buf, p)
        if tag == 0 and ln == 0:
            return
        yield tag, p + 4, ln
        p += 4 + ln


def parse_preset(st):
    """the 0x3011 dump (webapp_valeton/reverse_valeton/valeton_dump.py, section 7 of the protocol map)"""
    out = {'index': struct.unpack_from('<I', st, 12)[0]}
    tag, o, ln = next(_tlvs(st, 16, len(st)))
    if tag != 0x3010:
        raise PedalError('not a preset dump (tlv %#x)' % tag)
    for t, p, l in _tlvs(st, o + 20, o + ln):
        if t == 0x3020:
            out['name'] = st[p + 8:p + 40].split(b'\0')[0].decode('latin1')
        elif t == 0x3030:
            out['chain'] = list(st[p:p + 12])
            mods = []
            for i in range(12):
                b = p + 12 + 68 * i
                on, fxid = struct.unpack_from('<II', st, b)
                mods.append({'slot': SLOTS[i], 'enabled': bool(on), 'fxid': fxid,
                             'params': list(struct.unpack_from('<15f', st, b + 8))})
            out['modules'] = mods
    return out


# ---- audio over USB -----------------------------------------------------------------------------------------
def audio_device():
    import sounddevice as sd
    for i, d in enumerate(sd.query_devices()):
        if 'GP-150' in d['name'] and d['max_input_channels'] >= 6 and d['max_output_channels'] >= 4:
            return i
    raise PedalError('GP-150 USB audio device not found')


def playrec(signal, during=None, device=None):
    """play `signal` (float array) into the chain (re-amp), record the processed L/R; during(t0) runs while it
    plays (e.g. send a command), t0 = time.monotonic() at the start. -> (left, right) arrays"""
    import numpy as np
    import sounddevice as sd
    dev = audio_device() if device is None else device
    out = np.zeros((len(signal), 4), np.float32)
    out[:, REAMP_OUT] = signal
    rec = sd.playrec(out, RATE, channels=6, device=(dev, dev), dtype='float32')
    t0 = time.monotonic()
    if during:
        during(t0)
    sd.wait()
    return rec[:, OUT_L].copy(), rec[:, OUT_R].copy()


def tone(freq=440.0, seconds=1.0, amp=0.1):
    import numpy as np
    t = np.arange(int(RATE * seconds)) / RATE
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def noise(seconds=1.0, amp=0.1, seed=150):
    import numpy as np
    return (amp * np.random.default_rng(seed).uniform(-1, 1, int(RATE * seconds))).astype(np.float32)


def burst(seconds=2.0, at=0.1, length=0.01, amp=0.3, freq=1000.0):
    """a short tone burst followed by silence: echoes show up as energy after it"""
    import numpy as np
    x = np.zeros(int(RATE * seconds), np.float32)
    n = int(RATE * length)
    s = int(RATE * at)
    t = np.arange(n) / RATE
    x[s:s + n] = amp * np.sin(2 * np.pi * freq * t) * np.hanning(n)
    return x


def rms(x):
    import numpy as np
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def thd(x, freq=440.0):
    import numpy as np
    X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    h = []
    for n in range(1, 6):
        k = int(np.argmin(np.abs(f - freq * n)))
        h.append(X[max(0, k - 3):k + 4].max())
    return float(np.sqrt(sum(v * v for v in h[1:])) / max(h[0], 1e-12))


def band_db(x, lo, hi):
    """energy in [lo, hi) Hz, dB"""
    import numpy as np
    X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    return float(10 * np.log10(X[(f >= lo) & (f < hi)].sum() + 1e-20))


def envelope(x, ms=5.0):
    """rms per window of `ms`"""
    import numpy as np
    n = int(RATE * ms / 1000)
    k = len(x) // n
    return np.sqrt(np.mean(np.square(x[:k * n].reshape(k, n)), axis=1))
