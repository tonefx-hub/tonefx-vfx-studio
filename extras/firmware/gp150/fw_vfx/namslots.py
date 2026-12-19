"""More NAM slots (recipe op "nam-slots"; docs/mais-slots-nam.md): patches the immediates of the app's NAM repository, which holds 20.

GP-150 and GP-180 V1.1.1 (the GP-180 sites are the GP-150 ones moved: see SHIFT). Nothing moves: every site keeps its instruction and gets another immediate. A site whose bytes are neither the factory
ones nor the patched ones refuses the whole image.

The first boot of a patched image finds directory headers of 21 slots, not N + 1, erases the directory and writes an empty one: **the 20
NAM slots are lost** and have to be sent again. Going back to the factory app does the same to the N slots.

The slot number is also the data block it uses, so the region is 3 directory sectors of 4 KB and N + 4 blocks of 8 KB from 0xb48000.
"""
import struct

SLOTS_FACTORY, SLOTS_MAX = 20, 100              # 100: what the names reply (0x1092) holds
DIRECTORY, BLOCK, SPARE = 0x3000, 0x2000, 4     # the repository: 3 sectors of directory, then the blocks
COUNT_SITE = 0xe8e8                             # movs r0,#N+1: the count every user of the repository asks for
DESCRIPTOR_SITE = 0x26ad0                       # mov.w r1,#size of the region
NAMES_SITE = 0x1b148                            # cmp r4,#N+1 in the names reply (0x1092)

# the sites above are the GP-150's; the GP-180 app has the same code at other addresses (found by fw_vfx/docs/gp180-nam-slots.md):
# the repository code (0xe4cc..0xed1e and the count) moved by one amount, the names reply and the descriptor by their own
SHIFT = {'GP-150': {'repository': 0, 'names': 0, 'descriptor': 0},
         'GP-180': {'repository': 0x15c, 'names': 0x42c, 'descriptor': 0x450}}
MODELS = tuple(SHIFT)

# (address, factory bytes, offset of the immediate byte, which value goes there)
SITES = tuple((a, bytes.fromhex(h), i, k) for a, h, i, k in (
    # the count
    (0xe8e8, '1520', 0, 'n1'),
    # bounds of a slot number
    (0xe4d6, '1528', 0, 'n1'), (0xe560, '1428', 0, 'n'), (0xe7fe, '1528', 0, 'n1'), (0xe834, '1528', 0, 'n1'), (0xe84c, '1528', 0, 'n1'),
    (0xe87c, '152d', 0, 'n1'), (0xe9b4, '1428', 0, 'n'), (0xea04, '152c', 0, 'n1'), (0xea5c, '1528', 0, 'n1'), (0xea86, '142b', 0, 'n'),
    (0xed1e, '1428', 0, 'n'),
    # the directory header: written by the format, checked by the init (0xe668, 0xe67c) and by the scan (0xe94a, 0xe964)
    (0xe5ec, '1527', 0, 'n1'), (0xe5e8, '4ff01808', 2, 'blocks'), (0xe668, '1528', 0, 'n1'), (0xe67c, '1828', 0, 'blocks'),
    (0xe94a, 'bef1150f', 2, 'n1'), (0xe964, 'bbf1180f', 2, 'blocks'),
    # how many directory sectors the format writes
    (0xe6a2, '00f11401', 2, 'n'), (0xe74a, '00f11401', 2, 'n'),
    # the names reply 0x1092
    (0x1b148, '152c', 0, 'n1'),
))
DESCRIPTOR_FACTORY = bytes.fromhex('4ff44c31')  # mov.w r1,#0x33000


def sites(model):
    """(count site, descriptor site, [(address, factory bytes, offset of the immediate, kind)]) of `model`'s app"""
    m = SHIFT[model]
    out = [(a + (m['names'] if a == NAMES_SITE else m['repository']), f, i, k) for a, f, i, k in SITES]
    return COUNT_SITE + m['repository'], DESCRIPTOR_SITE + m['descriptor'], out


def region_size(n):
    return DIRECTORY + BLOCK * (n + SPARE)


def _mov_r1(value):
    """mov.w r1,#value (Thumb-2 modified immediate: an 8-bit pattern with its top bit set, rotated)"""
    for rot in range(8, 32):
        imm8 = ((value << rot) | (value >> (32 - rot))) & 0xFFFFFFFF
        if 0x80 <= imm8 <= 0xFF:
            i, imm3, a = rot >> 4, (rot >> 1) & 7, rot & 1
            return struct.pack('<HH', 0xF04F | i << 10, imm3 << 12 | 1 << 8 | a << 7 | imm8 & 0x7F)
    raise ValueError('%#x is not a Thumb-2 immediate' % value)


def _patched(factory, at, value):
    out = bytearray(factory)
    out[at] = value
    return bytes(out)


def _itcm(project, b):
    return struct.unpack_from('<I', b, 0x10)[0] - project.fw.section('b').flash


def count(project, b):
    """the NAM slots of the app in section b `b`: 20 unless this patch was applied"""
    if project.model not in SHIFT:
        return SLOTS_FACTORY
    at = _itcm(project, b) + sites(project.model)[0]
    if bytes(b[at + 1:at + 2]) != b'\x20':
        return SLOTS_FACTORY
    return b[at] - 1


def install(project, b, n=SLOTS_MAX):
    """section b (bytes) with the repository of `n` NAM slots"""
    if project.model not in SHIFT or project.fw.version != 'V1.1.1':
        raise ValueError('nam-slots is mapped for the GP-150 and GP-180 V1.1.1 only')
    if not SLOTS_FACTORY < n <= SLOTS_MAX:
        raise ValueError('nam-slots: %d..%d slots' % (SLOTS_FACTORY + 1, SLOTS_MAX))
    b = bytearray(b)
    itcm = _itcm(project, b)
    have = count(project, b)
    values = {k: {'n': k_, 'n1': k_ + 1, 'blocks': k_ + SPARE} for k, k_ in (('old', have), ('new', n))}
    _, descriptor, table = sites(project.model)
    for a, factory, i, kind in table:
        got = bytes(b[itcm + a:itcm + a + len(factory)])
        was = factory if have == SLOTS_FACTORY else _patched(factory, i, values['old'][kind])
        if got != was:
            raise ValueError('nam-slots: %#x holds %s, not %s; nothing was patched' % (a, got.hex(), was.hex()))
        b[itcm + a:itcm + a + len(factory)] = _patched(factory, i, values['new'][kind])
    was = DESCRIPTOR_FACTORY if have == SLOTS_FACTORY else _mov_r1(region_size(have))
    if bytes(b[itcm + descriptor:itcm + descriptor + 4]) != was:
        raise ValueError('nam-slots: the descriptor at %#x is not the expected one; nothing was patched' % descriptor)
    b[itcm + descriptor:itcm + descriptor + 4] = _mov_r1(region_size(n))
    return bytes(b)
