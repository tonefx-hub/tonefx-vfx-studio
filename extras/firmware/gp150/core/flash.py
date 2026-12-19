"""Native firmware update for the GP-150 over raw MIDI - no Wine, no Valeton Suite.

Learned by observation from a Windows USB capture of a working Suite update
(webapp_valeton/reverse_valeton/captures/firmware-updagrade.pcapng, primeiro-teste.bin), as
docs/plano-gravacao-linux.md asks: the generator below reproduces every host->pedal frame of that
capture byte for byte (`golden`), and nothing is sent to a pedal unless that test passes.

Wire frame (both directions, one SysEx each):

    F0 7F <chk> <tot_lo7> <tot_hi7> <off_lo7> <off_hi7> <seq> <frag> <payload as nibbles> F7

    chk   = CRC-8 (poly 0x31, init 0, no reflection) over the frame from <tot_lo7> to the last
            nibble, masked to 7 bits
    tot   = length of the whole logical message (14 bits), off = offset of this fragment in it
    seq   = 7-bit message counter of the sender (each side has its own); an ACK is a frame with
            tot = 0 that repeats the seq it acknowledges
    frag  = fragment index (host); the pedal sends 1 in its single-frame messages
    a logical message is cut into fragments of 119 bytes (238 nibbles)

Logical message (the payload):

    01 <crc> <len u16> <body>          crc = CRC-8/0x31 of body, len = len(body)
    body = <grp u16> <cmd u16> <cmd u16> <0002 u16> <arguments>

Update session (bootloader, USB 84ef:0187), host side, each message ACKed by the pedal and answered
with 0009/<cmd>, which the host ACKs in turn:

    ACK seq 0                                      sync
    0103 1070                                      open; the pedal answers with a 0103/1070 info
    per section b c d e f g h (container order):
        0001 0020  id u16, crc (2 bytes, BE as in the container), 0 u32, flash u32, length u32,
                   block size u32 (0x1000), block count u32
        (1 s)
        0001 0030  index u16 (1-based), size u16, 4096 data bytes (the last block zero-padded)
        0001 0050  end of section
        (1 s)
    0000 0060      finish: the pedal programs the Bluetooth and PD controllers itself, reporting
                   0000/0080 progress 0..0x63 about once a second (each ACKed), then reboots

Entering the bootloader from normal mode (USB 84ef:0186) is one message, 0000 0070, whose arguments
describe the file to be flashed (CRC, size, model, version, unpacked size). It is built from the
file's own header; its layout is checked against the one captured instance.
"""
import collections
import os
import select
import struct
import time

FRAG = 119                     # payload bytes per fragment
BLOCK = 0x1000
SEC_ORDER = 'bcdefgh'
VID = '84ef'
PID_NORMAL, PID_BOOT = '0186', '0187'


# ---- checksums and framing -------------------------------------------------------------------

def _crc8_table(poly=0x31):
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        t.append(c)
    return t


_T = _crc8_table()


def crc8(data):
    c = 0
    for b in data:
        c = _T[c ^ b]
    return c


def nibbles(data):
    out = bytearray()
    for b in data:
        out += bytes((b >> 4, b & 0x0F))
    return bytes(out)


def unnibble(n):
    return bytes((n[i] << 4) | n[i + 1] for i in range(0, len(n) - 1, 2))


def _frame(total, off, seq, frag, chunk):
    body = bytes((total & 0x7F, total >> 7, off & 0x7F, off >> 7, seq & 0x7F, frag & 0x7F)) + nibbles(chunk)
    return b'\xf0\x7f' + bytes((crc8(body) & 0x7F,)) + body + b'\xf7'


def frames(seq, payload):
    """one logical message -> its SysEx frames"""
    if len(payload) >= 1 << 14:
        raise ValueError('message too long: %d' % len(payload))
    return [_frame(len(payload), off, seq, i, payload[off:off + FRAG])
            for i, off in enumerate(range(0, len(payload), FRAG))]


def ack(seq):
    return _frame(0, 0, seq, 0, b'')


# session handshake: a header-only frame with 01 03 in the offset field; the pedal answers 02 03.
# The Suite sends it before 'open', in normal mode and in the bootloader alike.
SYNC = _frame(0, 0x0181, 0, 0, b'')            # f0 7f 51 00 00 01 03 00 00 f7


def is_sync_reply(p):
    return p['total'] == 0 and p['off'] == 0x0182 and p['seq'] == 0


def parse_frame(f):
    """SysEx frame -> dict, or None if it is not this protocol / fails its checksum"""
    if len(f) < 10 or f[0] != 0xF0 or f[1] != 0x7F or f[-1] != 0xF7:
        return None
    body = f[3:-1]
    if crc8(body) & 0x7F != f[2] or any(b > 0x7F for b in body):
        return None
    nib = body[6:]
    if len(nib) % 2:
        return None
    head = dict(total=body[0] | (body[1] << 7), off=body[2] | (body[3] << 7), seq=body[4], frag=body[5])
    if any(b > 0x0F for b in nib):          # not a nibble payload: a control frame the capture never showed
        return dict(head, data=None, raw=bytes(nib))
    return dict(head, data=unnibble(nib))


def message(body):
    return bytes((0x01, crc8(body))) + struct.pack('<H', len(body)) + body


def parse_message(payload):
    """logical payload -> (grp, cmd, body) or None. The pedal's answers to update commands are the
    shortest messages: 01 <crc> 04 00 | 09 00 <cmd u16>  (grp 0x0009 = "done", cmd = the command)"""
    if len(payload) < 8 or payload[0] != 0x01:
        return None
    n = struct.unpack_from('<H', payload, 2)[0]
    body = payload[4:4 + n]
    if len(body) != n or crc8(body) != payload[1]:
        return None
    grp, cmd = struct.unpack_from('<HH', body, 0)
    return grp, cmd, body


def _cmd(grp, cmd, args=b''):
    return message(struct.pack('<HHHH', grp, cmd, cmd, 2) + args)


# ---- the messages ------------------------------------------------------------------------------

def msg_open():
    return _cmd(0x0103, 0x1070)


def msg_section_start(sec, data):
    count = (len(data) + BLOCK - 1) // BLOCK
    args = struct.pack('<H', ord(sec.tag)) + struct.pack('>H', sec.crc) + struct.pack('<IIIII', 0, sec.flash, len(data), BLOCK, count)
    return _cmd(0x0001, 0x0020, args)


def msg_block(index, chunk):
    return _cmd(0x0001, 0x0030, struct.pack('<HH', index, len(chunk)) + chunk.ljust(BLOCK, b'\0'))


def msg_section_end():
    return _cmd(0x0001, 0x0050)


def msg_finish():
    return _cmd(0x0000, 0x0060)


def msg_enter_update(blob):
    """normal mode -> bootloader, describing the file about to be flashed (layout from the capture)"""
    h = blob
    args = (bytes(4) + h[4:6] + b'\xff\xff' + struct.pack('<I', struct.unpack_from('<H', h, 6)[0])
            + h[8:12] + h[0x0C:0x1C] + h[0x1C:0x20] + struct.pack('<HH', h[0x20], h[0x21])
            + struct.pack('<I', struct.unpack_from('<H', h, 0x22)[0]) + h[0x24:0x28] + h[0x28:0x38])
    return _cmd(0x0000, 0x0070, args)


def sections(fw):
    """the container's sections in update order, refusing anything unexpected"""
    tags = [s.tag for s in fw.sections]
    if tags != list(SEC_ORDER):
        raise ValueError('sections %s, expected %s' % (''.join(tags), SEC_ORDER))
    return [(s, fw.data(s.tag)) for s in fw.sections]


def plan(fw):
    """the host's logical messages of a whole update, in order: (label, payload)"""
    yield 'open', msg_open()
    for sec, data in sections(fw):
        yield 'start %s' % sec.tag, msg_section_start(sec, data)
        for i in range(0, len(data), BLOCK):
            yield 'block %s %d' % (sec.tag, i // BLOCK + 1), msg_block(i // BLOCK + 1, data[i:i + BLOCK])
        yield 'end %s' % sec.tag, msg_section_end()
    yield 'finish', msg_finish()


def check_image(fw):
    """refuse an image the bootloader should not get"""
    if fw.model != 'GP-150':
        raise ValueError('image is for %s: the native update was only verified on the GP-150 (USB ids, bootloader '
                         'and golden capture are the GP-150\'s); write it with the Valeton Suite' % fw.model)
    bad = [tag for tag, ok in fw.verify() if not ok]
    if bad:
        raise ValueError('CRC wrong for %s (run gp150-htfw seal / gp apply again)' % ', '.join(bad))
    sections(fw)


# ---- capture reader (USBPcap pcapng from Windows) and the golden test ---------------------------

_CIN_LEN = {0x4: 3, 0x5: 1, 0x6: 2, 0x7: 3}


def capture_frames(path, ep_out=0x03, ep_in=0x83):
    """USB-MIDI SysEx frames of a USBPcap capture: yields (time, 'host'|'pedal', frame bytes)"""
    f = open(path, 'rb').read()
    i, t0, cur = 0, None, {ep_out: bytearray(), ep_in: bytearray()}
    while i + 12 <= len(f):
        btype, blen = struct.unpack_from('<II', f, i)
        if btype == 6:
            th, tl, cap = struct.unpack_from('<III', f, i + 12)
            d = f[i + 28:i + 28 + cap]
            ts = ((th << 32) | tl) / 1e6
            t0 = ts if t0 is None else t0
            hl, _irp, _st, _fn, info, _bus, _dev, ep, tt, dl = struct.unpack_from('<HQIHBHHBBI', d, 0)
            data = d[hl:hl + dl]
            if tt == 3 and ep in cur and (ep == ep_out) == (info & 1 == 0):
                for k in range(0, len(data) - 3, 4):
                    cin = data[k] & 0x0F
                    if cin not in _CIN_LEN:
                        continue
                    cur[ep] += data[k + 1:k + 1 + _CIN_LEN[cin]]
                    if cin != 0x4:
                        yield ts - t0, 'host' if ep == ep_out else 'pedal', bytes(cur[ep])
                        cur[ep].clear()
        i += blen


def golden(capture, fw, log=print):
    """compare every host->pedal frame of the capture's update session with what plan(fw) generates.
    Returns (ok, details). The session starts at the host's sync ACK (seq 0) and ends at 'finish'."""
    host = [fr for t, who, fr in capture_frames(capture) if who == 'host']
    # the update session: the first 'open' right after a SYNC, followed by a section start
    want_open = frames(0, msg_open())[0]
    start = None
    for i in range(1, len(host)):
        if host[i] == want_open and host[i - 1] == SYNC:
            nxt = next((parse_frame(f) for f in host[i + 1:] if parse_frame(f) and parse_frame(f)['total']), None)
            m = parse_message(nxt['data']) if nxt and nxt['off'] == 0 else None
            if m and m[1] == 0x0020:
                start = i
                break
    if start is None:
        return False, 'no update session (SYNC + open + section start) in the capture'
    seq, expected = 0, []
    for label, payload in plan(fw):
        expected.append((label, frames(seq, payload)))
        seq = (seq + 1) & 0x7F
    # host traffic of the session without its ACKs, and with exact retransmissions folded
    got = [fr for fr in host[start:] if parse_frame(fr) and parse_frame(fr)['total']]
    gi, n_frames, retx = 0, 0, []
    for m, (label, frs) in enumerate(expected):
        # a retransmission repeats the previous message whole before this one starts
        prev = expected[m - 1][1] if m else None
        while prev and got[gi:gi + len(prev)] == prev:
            gi += len(prev)
            retx.append(expected[m - 1][0])
        for k, fr in enumerate(frs):
            if gi >= len(got):
                return False, 'capture ends before %s (fragment %d)' % (label, k)
            if got[gi] != fr:
                return False, 'differs at %s, fragment %d of %d:\n  want %s\n  got  %s' % (
                    label, k, len(frs), fr.hex(' ')[:120], got[gi].hex(' ')[:120])
            gi += 1
            n_frames += 1
    return True, '%d messages, %d frames identical%s' % (
        len(expected), n_frames, ' (capture retransmitted: %s)' % ', '.join(retx) if retx else '')


# ---- the pedal ---------------------------------------------------------------------------------

def pedal_usb():
    """'0186', '0187' or None"""
    base = '/sys/bus/usb/devices'
    for d in sorted(os.listdir(base)):
        p = os.path.join(base, d)
        try:
            if open(os.path.join(p, 'idVendor')).read().strip() == VID:
                return open(os.path.join(p, 'idProduct')).read().strip()
        except OSError:
            continue
    return None


def pedal_rawmidi():
    """/dev/snd/midiC<card>D0 of the pedal, or None (the card whose MIDI device is named GP-150)"""
    try:
        cards = sorted(c for c in os.listdir('/proc/asound') if c.startswith('card'))
    except OSError:
        return None
    for card in cards:
        info = '/proc/asound/%s/midi0' % card
        try:
            if 'GP-150' in open(info).read():
                path = '/dev/snd/midiC%sD0' % card[4:]
                if os.path.exists(path):
                    return path
        except OSError:
            continue
    return None


class DeviceError(Exception):
    pass


def midi_owner(dev):
    """who has the pedal's raw MIDI device open: 'PID 1234 (chrome)' for each owner the kernel lists in /proc/asound/cardN/midi0, or '' if none/unknown.
    (ALSA's raw MIDI is exclusive: a program that opens it while another holds it WAITS FOREVER unless it opens with O_NONBLOCK, so open it that way and ask this.)"""
    import re
    m = re.search(r'midiC(\d+)D(\d+)$', dev or '')
    if not m:
        return ''
    try:
        txt = open('/proc/asound/card%s/midi%s' % (m.group(1), m.group(2))).read()
    except OSError:
        return ''
    out = []
    for pid in dict.fromkeys(re.findall(r'Owner PID\s*:\s*(\d+)', txt)):
        try:
            name = open('/proc/%s/comm' % pid).read().strip()
        except OSError:
            name = '?'
        out.append('PID %s (%s)' % (pid, name))
    return ', '.join(out)


def check_free(dev):
    """raises DeviceError at once, naming the owner, if another program holds the pedal's raw MIDI device (never blocks)"""
    import errno
    try:
        os.close(os.open(dev, os.O_RDWR | os.O_NONBLOCK))
    except OSError as e:
        if e.errno == errno.EBUSY:
            raise DeviceError('%s is busy%s: close that program (a browser tab with the editor / Web MIDI, the Valeton Suite, anything using the pedal MIDI)'
                              % (dev, (', held by ' + midi_owner(dev)) if midi_owner(dev) else ''))
        raise


def open_device(wait=15.0):
    """the pedal's raw MIDI node, opened once to prove it is usable. Right after the pedal re-enumerates (it
    does when it enters update mode) the node can exist for a moment before udev gives the user access, or
    before it exists at all: retry those for `wait` seconds. EBUSY (another program has it) fails at once."""
    import errno
    end = time.monotonic() + wait
    shown = False
    while True:
        dev = pedal_rawmidi()
        err = None
        if dev:
            try:
                os.close(os.open(dev, os.O_RDWR | os.O_NONBLOCK))      # O_NONBLOCK: without it a busy device makes open() wait forever
                return dev
            except OSError as e:
                if e.errno == errno.EBUSY:
                    check_free(dev)                                     # raises with the owner's name
                    raise DeviceError('%s is busy (%s)' % (dev, e))
                if e.errno not in (errno.EACCES, errno.EPERM, errno.ENOENT, errno.ENODEV):
                    raise DeviceError('cannot open %s: %s' % (dev, e))
                err = e
        if time.monotonic() >= end:
            if dev:
                raise DeviceError('no access to %s after %d s (%s): is your user allowed to use the sound devices '
                                  '(udev ACL / audio group)?' % (dev, wait, err))
            raise DeviceError('the pedal has no raw MIDI device (USB: %s). wine/suite.sh --check' % pedal_usb())
        if not shown:
            print('waiting for the pedal MIDI device (%s)...' % (err or 'not there yet'))
            shown = True
        time.sleep(0.25)


SNDRV_RAWMIDI_IOCTL_DRAIN = 0x40045731     # _IOW('W', 0x31, int)


FRAME_GAP = 0.002                          # seconds between two frames (the Suite: ~2.1 ms on average)


class Link:
    """the update protocol over one raw MIDI device"""

    def __init__(self, path, log=print, trace=None):
        check_free(path)                       # fail at once (naming the owner) instead of waiting for a busy device
        self.fd = os.open(path, os.O_RDWR)
        self._last = 0.0                       # monotonic time of the last frame written
        self.log = log
        self.trace = trace                     # file object: every frame both ways, with time
        self.t0 = time.monotonic()
        self.rx = bytearray()
        self.pending = []                      # parsed pedal frames not consumed yet
        self.partial = None                    # pedal logical message being reassembled
        self.seq = 0                           # host message counter
        self.seen = collections.deque(maxlen=8)   # the pedal's last messages (seq, payload), to recognise repeats
                                               # (not forever: its 7-bit seq wraps every 128 messages, and its
                                               # answers to successive blocks are identical - a longer memory
                                               # took block 128's answer for a repeat and the update stalled)
        self.retries = 0

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass

    def _t(self, who, fr):
        if self.trace:
            self.trace.write('%9.4f %s %s\n' % (time.monotonic() - self.t0, who, fr.hex(' ')))

    def write(self, frs):
        """the frames of one message, paced: the pedal drops frames sent faster than the Suite sends them (the
        Windows capture spaces them ~2 ms; written back to back the pedal answered with a NAK frame (offset
        0x303) after the 8th-10th fragment and refused the update, 2026-11-09)"""
        for fr in frs:
            wait = self._last + FRAME_GAP - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._t('host ', fr)
            os.write(self.fd, fr)
            self._last = time.monotonic()
        self.drain()

    def drain(self):
        import fcntl
        fcntl.ioctl(self.fd, SNDRV_RAWMIDI_IOCTL_DRAIN, struct.pack('i', 0))   # out on the wire

    def _read_frames(self, timeout):
        """parsed pedal frames that arrive within `timeout` (returns as soon as one does)"""
        out = []
        end = time.monotonic() + timeout
        while not out:
            left = end - time.monotonic()
            if left <= 0:
                break
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                break
            try:
                chunk = os.read(self.fd, 4096)
            except OSError as e:
                raise ConnectionError('pedal went away (%s)' % e)
            if not chunk:
                raise ConnectionError('pedal went away')
            self.rx += chunk
            while True:
                s = self.rx.find(0xF0)
                if s < 0:
                    self.rx.clear()
                    break
                e = self.rx.find(0xF7, s)
                if e < 0:
                    del self.rx[:s]
                    break
                fr = bytes(self.rx[s:e + 1])
                del self.rx[:e + 1]
                self._t('pedal', fr)
                p = parse_frame(fr)
                if p:
                    out.append(p)
        return out

    def _pump(self, timeout):
        """process incoming frames for up to `timeout`: ACK every pedal message (repeats included,
        that is what the pedal resends them for) and queue ACKs and complete messages"""
        for p in self._read_frames(timeout):
            if p['data'] is None:
                raise RuntimeError('the pedal sent a control frame this updater does not know (offset %#x, seq %d, '
                                   'payload %s): it is in the trace; the pedal probably refused the update'
                                   % (p['off'], p['seq'], p['raw'].hex(' ')))
            if is_sync_reply(p):
                self.pending.append(('sync', 0, None))
                continue
            if p['total'] == 0:
                self.pending.append(('ack', p['seq'], None))
                continue
            if p['off'] == 0:
                self.partial = [p['seq'], p['total'], bytearray()]
            if not self.partial or self.partial[0] != p['seq']:
                continue
            self.partial[2] += p['data']
            if len(self.partial[2]) >= self.partial[1]:
                seq, total, data = self.partial
                self.partial = None
                self.write([ack(seq)])
                payload = bytes(data[:total])
                if (seq, payload) in self.seen:
                    continue                                   # a repeat: ACKed again, not re-processed
                self.seen.append((seq, payload))
                self.pending.append(('msg', seq, payload))

    def wait(self, kind, match, timeout):
        end = time.monotonic() + timeout
        while True:
            for i, (k, seq, payload) in enumerate(self.pending):
                if k == kind and match(seq, payload):
                    del self.pending[i]
                    return seq, payload
            left = end - time.monotonic()
            if left <= 0:
                return None
            self._pump(min(left, 0.5))

    def drain_messages(self):
        """pedal messages queued so far (consumes them)"""
        msgs = [(s, p) for k, s, p in self.pending if k == 'msg']
        self.pending = [x for x in self.pending if x[0] != 'msg']
        return msgs

    def sync(self, timeout=3.0, tries=3):
        for _ in range(tries):
            self.write([SYNC])
            if self.wait('sync', lambda s, p: True, timeout) is not None:
                return True
        return False

    def transact(self, label, payload, expect_cmd, timeout=5.0, tries=3):
        """send one message, wait for its ACK and the pedal's answer; returns the answer (grp, cmd, body)"""
        seq = self.seq
        frs = frames(seq, payload)
        for attempt in range(tries):
            if attempt:
                self.retries += 1
                self.log('  %s: no answer, resending (%d/%d)' % (label, attempt + 1, tries))
            self.write(frs)
            if self.wait('ack', lambda s, p: s == seq, timeout) is None:
                continue
            # open is answered with its own grp/cmd (0103/1070); update commands with 0009/<cmd>. In normal mode the
            # pedal also pushes its own events (0x3031, 0x3034 ...) between the ACK and the answer: those are skipped,
            # only the message with the expected command is the answer.
            def is_answer(s, p):
                m = parse_message(p)
                return m is not None and (expect_cmd is None or m[1] == expect_cmd)
            got = self.wait('msg', is_answer, timeout)
            if got is None:
                continue
            m = parse_message(got[1])
            self.seq = (self.seq + 1) & 0x7F
            return m
        raise TimeoutError('%s: the pedal did not answer after %d tries' % (label, tries))


def flash(fw, device, log=print, trace=None, progress=None, pause=1.0, timeout=8.0):
    """the whole update over `device`; the pedal must be in the bootloader (84ef:0187).
    `pause`: the Suite's 1 s after each section start and end; `timeout`: per message (Windows saw
    at most 60 ms for a block; the Suite under Wine failed with ~1 s, so this is generous)"""
    check_image(fw)
    link = Link(device, log=log, trace=trace)
    try:
        if not link.sync():
            raise TimeoutError('the pedal does not answer (is it in update mode, 84ef:0187?)')
        m = link.transact('open', msg_open(), 0x1070)
        log('bootloader answered: %s' % m[2].hex(' '))
        secs = sections(fw)
        total = sum((len(d) + BLOCK - 1) // BLOCK for _, d in secs)
        done = 0
        t_start = time.monotonic()
        for sec, data in secs:
            n = (len(data) + BLOCK - 1) // BLOCK
            log('section %s: flash %#x, %d bytes, %d blocks' % (sec.tag, sec.flash, len(data), n))
            link.transact('start %s' % sec.tag, msg_section_start(sec, data), 0x0020)
            time.sleep(pause)
            for i in range(n):
                chunk = data[i * BLOCK:(i + 1) * BLOCK]
                link.transact('block %s %d' % (sec.tag, i + 1), msg_block(i + 1, chunk), 0x0030, timeout=timeout)
                done += 1
                if progress:
                    progress(done, total, sec.tag, time.monotonic() - t_start)
            link.transact('end %s' % sec.tag, msg_section_end(), 0x0050, timeout=timeout)
            time.sleep(pause)
        log('all sections sent; the pedal now programs Bluetooth/PD and reboots (about a minute)')
        # finish: ACK only, then 0080 progress messages until the pedal resets its USB
        link.write(frames(link.seq, msg_finish()))
        last = -1
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                link._pump(2.0)
            except ConnectionError:
                log('pedal rebooted')
                return True
            for seq, payload in link.drain_messages():
                m = parse_message(payload)
                if m and m[1] == 0x0080 and len(m[2]) >= 12:
                    pct = struct.unpack_from('<H', m[2], 10)[0]
                    if pct != last:
                        last = pct
                        if progress:
                            progress(pct, 0x63, 'BT/PD', time.monotonic() - t_start)
        log('no reboot seen within 3 minutes after finish (last progress %d%%)' % last)
        return False
    finally:
        link.close()


def enter_update(blob, device, log=print, trace=None, timeout=20.0, attempts=3):
    """normal mode -> bootloader. Returns True once 84ef:0187 is on the bus. The session is retried (`attempts`): in
    normal mode the pedal talks on its own and the open can fail on a busy moment."""
    for attempt in range(attempts):
        if attempt:
            log('  enter update mode: retrying (%d/%d)' % (attempt + 1, attempts))
            time.sleep(2.0)
        # inside an open session, as the Suite does (it sent it as its 8th message, seq 7)
        link = Link(device, log=log, trace=trace)
        try:
            if not link.sync():
                raise TimeoutError('the pedal does not answer SYNC')
            link.transact('open', msg_open(), 0x1070)
            seq = link.seq
            link.write(frames(seq, msg_enter_update(blob)))
            ok = link.wait('ack', lambda s, p: s == seq, 3.0) is not None
            log('pedal %s the update request' % ('acknowledged' if ok else 'did not acknowledge'))
        except ConnectionError:
            pass                                   # it may reset its USB before we read the ACK
        except (RuntimeError, TimeoutError) as ex:
            log('  enter update mode: %s' % ex)
            continue
        finally:
            link.close()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pedal_usb() == PID_BOOT and pedal_rawmidi():
                return True
            time.sleep(0.5)
    return False
