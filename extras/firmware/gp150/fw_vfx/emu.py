"""VFX in the UI emulator: NAM slots 1..20 holding guests.

The emulated pedal has no flash directory (every NAM slot is empty). `NamSlots` answers the app's slot -> .vfx pointer (nam_ptr) and slot -> name
(nam_name, core/targets.py) from the files you give it; load() writes them before the boot, where the VFX hook (listext.c) reads the slots in lib_init.

    s = NamSlots(u, {1: (namb_bytes, 'LabEcho'), 2: (namb_bytes, 'Quarter')})
    s.install()          # the stubs
    s.load()             # the .vfx data (before the boot)
    ... boot ...
"""
import base64
import json
import struct

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

NAMB_AT, PTR_AT, NAMB_STRIDE = 0x81F00000, 0x81F40000, 0x2000
FIRST_SLOT, N_SLOTS = 1, 20                      # every NAM slot may hold a guest or a NAM model


HOOKED = bytes.fromhex('dff800f0')               # ldr.w pc,[pc,#0]: the first bytes of nam_ptr once listext.c has hooked it (the guard)
FALLBACK = 0x81F3F000                            # what the stub gives for slot 0: the app's "no capture" pointer


def write_ptr_stub(uc, fn, table):
    """the app's slot -> pointer function `fn` as a table of pointers at `table` (slot 1 first; slot 0 gives FALLBACK). Hooked by the guard, the
    stub goes where the function goes on (fn + 8), with the frame the 8 replaced bytes left: str lr / sub sp,#0x2c; the entry keeps the hook"""
    uc.mem_write(table - 4, struct.pack('<I', FALLBACK))
    if bytes(uc.mem_read(fn, 4)) == HOOKED:
        # add sp,#0x2c / subs r0,#1 / lsls r0,r0,#2 / ldr r1,[pc,#8] / ldr r0,[r1,r0] / ldr pc,[sp],#4 / nop / .word table
        uc.mem_write(fn + 8, struct.pack('<8H', 0xb00b, 0x3801, 0x0080, 0x4902, 0x5808, 0xf85d, 0xfb04, 0xbf00) + struct.pack('<I', table))
    else:       # subs r0,#1 / lsls r0,r0,#2 / ldr r1,[pc,#4] / ldr r0,[r1,r0] / bx lr / nop / .word table of pointers
        uc.mem_write(fn, struct.pack('<HHHHHH', 0x3801, 0x0080, 0x4901, 0x5808, 0x4770, 0xbf00) + struct.pack('<I', table))


def _stored(data):
    if data[:1] != b'{':
        return data
    build = next(b for b in json.loads(data)['builds'] if b['target'] == 'gp150')
    return base64.b64decode(build['binary']['data'])


class NamSlots:
    def __init__(self, u, slots):
        """slots: {NAM slot 1..20: (a .vfx file or what the slot keeps, the slot's name)}. A .vfx file (JSON) goes in as its gp150
        container, which is what the pedal stores."""
        slots = {k: (_stored(data), name) for k, (data, name) in slots.items()}
        for k, (namb, name) in slots.items():
            if not FIRST_SLOT <= k < FIRST_SLOT + N_SLOTS:
                raise ValueError('NAM slot %d: the slots are %d..%d' % (k, FIRST_SLOT, FIRST_SLOT + N_SLOTS - 1))
            if len(namb) > NAMB_STRIDE:
                raise ValueError('slot %d: %d bytes of .vfx, room for %d' % (k, len(namb), NAMB_STRIDE))
            if not (name.isascii() and 1 <= len(name) <= 15):
                raise ValueError('slot %d: the name %r must be 1 to 15 ASCII characters (the uploader\'s limit)' % (k, name))
        self.u, self.slots = u, dict(slots)
        # the app's: slot -> the pointer the NS engine reads in Init; slot -> the name it was uploaded with
        self.ptr_fn, self.name_fn = u.t.nam_ptr, u.t.nam_name
        self.asked = []

    def install(self):
        uc = self.u.uc
        uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, ud: self.asked.append(uc.reg_read(UC_ARM_REG_R0)), begin=self.ptr_fn, end=self.ptr_fn)
        write_ptr_stub(uc, self.ptr_fn, PTR_AT)              # slot -> the .vfx pointer, as the app does
        uc.hook_add(UC_HOOK_CODE, self._name, begin=self.name_fn, end=self.name_fn)
        uc.mem_write(self.name_fn, struct.pack('<HH', 0x2000, 0x4770))            # movs r0,#0 / bx lr: the hook writes the name

    def load(self):
        uc = self.u.uc
        uc.mem_write(PTR_AT, bytes(4 * N_SLOTS))
        for k, (namb, name) in self.slots.items():
            at = NAMB_AT + (k - FIRST_SLOT) * NAMB_STRIDE
            uc.mem_write(at, namb)
            uc.mem_write(PTR_AT + 4 * (k - FIRST_SLOT), struct.pack('<I', at))

    def _name(self, uc, addr, size, ud):
        slot, dst = uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)
        if slot in self.slots:
            uc.mem_write(dst, self.slots[slot][1].encode() + b'\0')
