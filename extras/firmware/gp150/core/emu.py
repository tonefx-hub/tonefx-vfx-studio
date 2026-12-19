"""Run a GP-150 effect module the way the pedal does, in unicorn (pip install unicorn).

The app's loader (ITCM 0x410c) copies the entry's code to its menu window's ITCM address and the rest
of the entry to the window's SDRAM address; the audio loop then calls, through 0x4378 / 0x4398:

    void Init(const float *knobs, const uint32_t *beat_ms);
    void Process(float *io, uint16_t nframes, const float *knobs, float *aux,
                 const uint8_t *enabled, const uint32_t *beat_ms, void *extra);

io is `nframes` stereo frames interleaved (L, R, ...), 64 per block, at 48 kHz. The app image is
mapped around the module, so a module that reads app memory sees the boot-time values.

RAM use is measured the way matribox-studio does it: the module's OCRAM and SDRAM windows are filled
with a sentinel before Init, and the highest byte that changed is what the module used.
"""
import math
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_MEM_INVALID, UcError
from unicorn import arm_const as A

BLOCK = 64
RATE = 48000
SENTINEL = 0xA5

MAP = [(0x00000000, 0x00080000),      # ITCM (app + effect code windows)
       (0x1FFF0000, 0x00010000),      # stack below DTCM
       (0x20000000, 0x00020000),      # DTCM
       (0x20200000, 0x00080000),      # OCRAM (app data + effect state windows)
       (0x80000000, 0x04000000),      # SDRAM 64 MB (app, assets, effect buffers)
       (0xE000E000, 0x00001000)]      # SCS (SysTick), for modules that time themselves
STACK_TOP = 0x20000000
SCRATCH = 0x20010000                  # io / aux / knobs / args, in DTCM
STOP = 0x00000FF0                     # 'b .' — return address for every call


class ModuleEmu:
    def __init__(self, entry, window, app=None, measure=True):
        self.entry, self.w = entry, window
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM_MAX)          # Thumb-2 + VFPv5 (vminnm/vrint/vcvt) like the M7
        for base, size in MAP:
            uc.mem_map(base, size)
        if app is not None:
            for va, d in app.segments:
                uc.mem_write(va, d)
        uc.mem_write(STOP, b'\xfe\xe7')
        uc.reg_write(A.UC_ARM_REG_C1_C0_2, uc.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
        uc.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
        self.faults = []
        uc.hook_add(UC_HOOK_MEM_INVALID, self._fault)
        w = window
        if measure:
            if w.iram_size:
                uc.mem_write(w.iram, bytes([SENTINEL]) * w.iram_size)
            if w.sram_size:
                uc.mem_write(w.sram, bytes([SENTINEL]) * w.sram_size)
        uc.mem_write(w.code, entry.code)
        if entry.const:
            uc.mem_write(w.sram, entry.const)
        self.knobs = [p.default for p in entry.params]
        self.slots = [0.0] * 15
        for p in entry.params:
            self.slots[p.idx] = p.default
        self.beat_ms = 500
        self.instructions = 0
        # an instruction budget makes unicorn count every instruction (2-3x slower); live play turns
        # it off (measure=False) - those modules already ran under the budget in check / selftest
        self.budget = 20_000_000 if measure else 0
        # Init's second argument: &beat_ms for ordinary effects; the CAB IR and NS ClONE engines
        # read it as a pointer to their data instead (see core.cab), and set this to override it
        self.init_arg = None

    def _fault(self, uc, access, addr, size, value, data):
        self.faults.append((access, addr, size, uc.reg_read(A.UC_ARM_REG_PC)))
        return False

    def set(self, name, value):
        for p in self.entry.params:
            if p.name.lower() == name.lower():
                self.slots[p.idx] = float(value)
                return
        raise KeyError(name)

    def _call(self, fn, args, stack_args=(), budget=None):
        uc = self.uc
        budget = self.budget if budget is None else budget
        sp = STACK_TOP - 0x100
        for i, v in enumerate(stack_args):
            uc.mem_write(sp + 4 * i, struct.pack('<I', v))
        for r, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3), args):
            uc.reg_write(r, v)
        uc.reg_write(A.UC_ARM_REG_SP, sp)
        uc.reg_write(A.UC_ARM_REG_LR, STOP | 1)
        try:
            uc.emu_start(fn | 1, STOP, count=budget)
        except UcError as e:
            raise RuntimeError('module faulted at pc=%#x: %s %s' % (uc.reg_read(A.UC_ARM_REG_PC), e,
                                                                   ['%#x' % f[1] for f in self.faults[:4]]))
        if budget and uc.reg_read(A.UC_ARM_REG_PC) & ~1 != STOP:
            raise RuntimeError('module did not return within %d instructions' % budget)

    def _write_args(self):
        uc = self.uc
        uc.mem_write(SCRATCH + 0x1000, struct.pack('<15f', *self.slots))                 # knobs
        uc.mem_write(SCRATCH + 0x1100, struct.pack('<IIII', self.beat_ms, 0, 0, 0))     # beat, extra
        return SCRATCH + 0x1000, SCRATCH + 0x1100

    def init(self):
        knobs, beat = self._write_args()
        self._call(self.entry.init, (knobs, beat if self.init_arg is None else self.init_arg))

    def process(self, left, right=None, enabled=True, aux=None):
        """one block (up to 64 frames); returns (left, right) lists of floats"""
        right = left if right is None else right
        n = len(left)
        uc = self.uc
        knobs, beat = self._write_args()
        io, auxp, en = SCRATCH, SCRATCH + 0x400, SCRATCH + 0x1200
        inter = [v for pair in zip(left, right) for v in pair]
        uc.mem_write(io, struct.pack('<%df' % (2 * n), *inter))
        a = aux if aux is not None else inter
        uc.mem_write(auxp, struct.pack('<%df' % len(a), *a))
        uc.mem_write(en, bytes([1 if enabled else 0, 0, 0, 0]))
        self._call(self.entry.process, (io, n, knobs, auxp), (en, beat, beat + 4))
        out = struct.unpack('<%df' % (2 * n), uc.mem_read(io, 8 * n))
        return list(out[0::2]), list(out[1::2])

    def process_raw(self, inter, enabled=True):
        """one block as raw bytes (interleaved little-endian float32 L/R, up to 64 frames) -> bytes;
        what the live chain uses, so samples go from one module to the next without Python floats"""
        n = len(inter) // 8
        uc = self.uc
        knobs, beat = self._write_args()
        io, auxp, en = SCRATCH, SCRATCH + 0x400, SCRATCH + 0x1200
        uc.mem_write(io, inter)
        uc.mem_write(auxp, inter)
        uc.mem_write(en, b'\x01\0\0\0' if enabled else b'\0\0\0\0')
        self._call(self.entry.process, (io, n, knobs, auxp), (en, beat, beat + 4))
        return bytes(uc.mem_read(io, 8 * n))

    def ram_used(self):
        """(ocram bytes, sdram bytes): highest offset in each window the module changed"""
        def high(base, size, skip=0):
            if not size:
                return 0
            d = bytes(self.uc.mem_read(base, size))
            for i in range(size - 1, skip - 1, -1):
                if d[i] != SENTINEL:
                    return i + 1
            return skip
        return high(self.w.iram, self.w.iram_size), high(self.w.sram, self.w.sram_size, len(self.entry.const))


def sine(freq, n, amp=0.5, phase=0):
    return [amp * math.sin(2 * math.pi * freq * (phase + i) / RATE) for i in range(n)]


def rms(x):
    return math.sqrt(sum(v * v for v in x) / max(1, len(x)))


def run(entry, window, app=None, blocks=32, freq=220.0, amp=0.5, settings=None, enabled=True):
    """Init, then `blocks` blocks of a sine; returns dict with rms in/out, ram, finite flag"""
    m = ModuleEmu(entry, window, app)
    for k, v in (settings or {}).items():
        m.set(k, v)
    m.init()
    xin, outl, outr = [], [], []
    for b in range(blocks):
        x = sine(freq, BLOCK, amp, b * BLOCK)
        l, r = m.process(x, enabled=enabled)
        xin += x
        outl += l
        outr += r
    finite = all(math.isfinite(v) for v in outl + outr)
    tail = slice(len(xin) * 3 // 4, None)           # measure after the modules' parameter ramps
    return dict(rms_in=rms(xin[tail]), rms_l=rms(outl[tail]), rms_r=rms(outr[tail]), finite=finite,
                ram=m.ram_used(), out=(outl, outr))
