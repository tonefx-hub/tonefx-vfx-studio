"""Valeton HTFW firmware container (GP-150 and family): read, replace sections, rebuild.

    0x00 'HTFW'
    0x04 u16 CRC-16/MODBUS of the file from offset 6, BIG-endian  (stamped last)
    0x08 u32 file size
    0x0C model name, 16 bytes
    0x24 u32 uncompressed payload size (sum of the section lengths)
    0x38 section records, 16 bytes each, until a record whose id is not 'a'..'z':
         [0:2] CRC-16/MODBUS of the section, big-endian   [3] id 'b'..'h'
         [4:8] flash address   [8:12] offset in the payload   [12:16] length
    packed images (V1.1.1+): u32 uncompressed length + LZO1X-1 stream right after the table
    raw images (V1.0.5): the payload right after the table

Everything not listed above is copied verbatim; model string and version label are never touched
(the boot software validates both). Format worked out in ../gp150-htfw (README, FINDINGS §1, §14).
"""
import hashlib
import struct

from . import lzo

# section b (application) is followed in flash by c at 0x740000, d (effect library) at 0x800000,
# e at 0x9C0000 ... sections g/h (Bluetooth SoC, PD controller) carry flash address 0.


def _crc_table():
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
        t.append(c)
    return t


_T = _crc_table()


def crc16_modbus(data):
    """poly 0x8005 reflected (0xA001), init 0xFFFF, no final xor"""
    c = 0xFFFF
    t = _T
    for b in data:
        c = (c >> 8) ^ t[(c ^ b) & 0xFF]
    return c


class Section:
    def __init__(self, rec_off, rec):
        self.rec = rec_off
        self.tag = chr(rec[3])
        self.crc = (rec[0] << 8) | rec[1]
        self.flash, self.off, self.len = struct.unpack_from('<III', rec, 4)

    def __repr__(self):
        return '<section %s flash=%#x off=%#x len=%#x crc=%#06x>' % (self.tag, self.flash, self.off, self.len, self.crc)


class Firmware:
    def __init__(self, blob):
        blob = bytes(blob)
        if blob[:4] != b'HTFW':
            raise ValueError('not an HTFW image')
        self.blob = blob
        self.model = blob[0x0C:0x1C].split(b'\0')[0].decode('ascii', 'replace')
        self.version = 'V%d.%d.%d' % (blob[0x1D], blob[0x1E], blob[0x1F])
        self.image_size = struct.unpack_from('<I', blob, 0x24)[0]
        self.sections = []
        o = 0x38
        while o + 16 <= len(blob) and 0x61 <= blob[o + 3] <= 0x7A and blob[o:o + 4] != b'\xff\xff\xff\xff':
            self.sections.append(Section(o, blob[o:o + 16]))
            o += 16
        self.table_end = o
        self.packed = len(blob) - self.image_size < self.table_end
        if self.packed:
            n = struct.unpack_from('<I', blob, o)[0]
            self.body = lzo.decompress(blob[o + 4:], n)
            self.header = blob[:o]
        else:
            self.header = blob[:len(blob) - self.image_size]
            self.body = blob[len(blob) - self.image_size:]
        if len(self.body) != self.image_size:
            raise ValueError('payload is %d bytes, header says %d' % (len(self.body), self.image_size))

    def section(self, tag):
        for s in self.sections:
            if s.tag == tag:
                return s
        raise KeyError('no section %r' % tag)

    def data(self, tag):
        s = self.section(tag)
        return self.body[s.off:s.off + s.len]

    def flash_limit(self, tag):
        """bytes available in flash for section `tag` before the next section that has a flash address"""
        s = self.section(tag)
        if not s.flash:
            return None
        nxt = sorted(x.flash for x in self.sections if x.flash > s.flash)
        return (nxt[0] - s.flash) if nxt else None

    def verify(self):
        """[(tag, ok)] for every section CRC, plus ('file', ok) for the whole-file CRC"""
        out = [(s.tag, crc16_modbus(self.data(s.tag)) == s.crc) for s in self.sections]
        stored = (self.blob[4] << 8) | self.blob[5]
        out.append(('file', crc16_modbus(self.blob[6:]) == stored))
        return out

    def build(self, replace=None):
        """New image with sections replaced ({tag: bytes}); recomputes every CRC, offset and size,
        re-packs with LZO1X when the source was packed, and stamps the whole-file CRC last."""
        replace = replace or {}
        hdr = bytearray(self.header)
        body = bytearray()
        for s in self.sections:
            d = bytes(replace.get(s.tag, self.data(s.tag)))
            lim = self.flash_limit(s.tag)
            if lim is not None and len(d) > lim:
                raise ValueError('section %s is %#x bytes, flash has room for %#x' % (s.tag, len(d), lim))
            struct.pack_into('>H', hdr, s.rec, crc16_modbus(d))
            struct.pack_into('<III', hdr, s.rec + 4, s.flash, len(body), len(d))
            body += d
        struct.pack_into('<I', hdr, 0x24, len(body))
        if self.packed:
            tail = struct.pack('<I', len(body)) + lzo.compress(bytes(body))
        else:
            tail = bytes(body)
        out = bytearray(bytes(hdr) + tail)
        struct.pack_into('<I', out, 0x08, len(out))
        struct.pack_into('>H', out, 0x04, crc16_modbus(bytes(out[6:])))
        return bytes(out)

    def describe(self):
        lines = ['model %s  version %s  %d bytes  sha256 %s' % (self.model, self.version, len(self.blob),
                                                             hashlib.sha256(self.blob).hexdigest()[:16]),
                 'payload %s, %d bytes' % ('LZO1X-packed' if self.packed else 'raw', self.image_size)]
        for s in self.sections:
            lim = self.flash_limit(s.tag)
            lines.append('  %s flash=%#09x len=%#09x crc=%04x%s' % (
                s.tag, s.flash, s.len, s.crc, '  (flash room %#x)' % lim if lim else ''))
        return '\n'.join(lines)
