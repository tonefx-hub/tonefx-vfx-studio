"""The GP-150's own interface, run in emulation: boots the app (section b) in unicorn and saves the LCD as a PNG.

What runs is the firmware's code, unchanged: __rt_entry -> main -> the boot (library, presets, settings) -> the
main loop, whose GUI task drives LVGL v8 (code in SDRAM). Only what needs hardware is replaced:

  - the FlexSPI flash driver (read / erase / program) works on a copy of the flash built from the image's sections;
    the user area (presets, settings) starts erased, so the app writes its factory defaults there on first boot;
  - the boot check over the bootloader (flash 0x4000, not in the update image) is skipped;
  - the audio DMA handshake (0x5d28) is skipped: it waits on a flag that only its ISR clears;
  - time: SysTick VAL runs down as it is read, the overflow counter and LVGL's tick follow it (no ISR runs);
  - double-precision VFP arithmetic, which unicorn's M-profile cores refuse: one instruction at a time on a second,
    A-profile core with the same registers;
  - LVGL's flush: the flush callback (0x80019645 -> 0x2fe41) transposes the area into a staging buffer at
    0x81e00000, sets the ST7789 window and sends it by DMA; the DMA ISR would then call lv_disp_flush_ready. Here the
    area is copied, at that call, into an emulated LCD memory (the screen as 320x240 RGB565), and the wait loop
    finds the flag already cleared.

0x81e00000 is not a framebuffer: it only holds the last area sent (transposed, packed from its start). Reading it as
a frame shows a partial flush as a stripe at the left; the screen lives in the controller's own memory (GRAM).
Screen ids are the registry's (FINDINGS §31): 0x00 boot splash, 0x01 home.

The addresses are per model (core/targets.py: GP-150 and GP-180 V1.1.1); another app is refused rather than run with wrong hooks.
Those in the text above are the GP-150's.
"""
import collections
import struct
import threading
import zlib

from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_HOOK_CODE, UC_MEM_WRITE, UC_ERR_INSN_INVALID)
from unicorn.arm_const import (UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R5, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_D0,
                               UC_ARM_REG_FPSCR, UC_ARM_REG_C1_C0_2, UC_ARM_REG_FPEXC,
                               UC_ARM_REG_XPSR)
from unicorn import arm_const

from . import targets

W, H = 320, 240
# addresses used here (core/targets.py): lcd_send (color_p, area): LVGL area, packed with stride = its width -> ST7789;
# ticks, the SysTick overflow counter; lv_tick+4, where lv_tick_inc adds; lv_flush_wait, _lv_disp_refr's
# while (draw_buf->flushing) wait_cb() with draw_buf in r5; screen, the current screen id (byte 0), previous (byte 1);
# boot_check, which compares 0x160 bytes at flash 0x4000 (bootloader) and resets if they differ; key_scan(pressed_mask, 0), the key
# state machine run by the 10 ms PIT callback; ui_post(type, key, ev, value), which queues a UI event (encoders post (3, enc, 0, steps))
REGIONS = [(0x0, 0x80000), (0x20000000, 0x80000), (0x20200000, 0x100000), (0x80000000, 0x4000000),
           (0x60000000, 0x1000000), (0x70000000, 0x400000)]
MMIO = [(0x40000000, 0x2400000), (0xe0000000, 0x100000)]
STOP = 0x7fff0
KEY_PERIOD_MS = 10
# Pressed-key bits (target.key_bits; active low in hardware). GP-150: mask = ~(raw | 0xffffe0c0); bits 0-5 come from an external chip
# read by 0x22518; bits 8-12 are GPIO pins (0x8540): GPIO3.2, GPIO3.3, GPIO2.26, GPIO1.19, GPIO1.20.


class UiEmu:
    def __init__(self, project):
        t = self.t = targets.for_project(project)
        self.p = project
        self.regs = {}
        self.poll = collections.Counter()
        self.systick = 0xffffff
        self.tick_reads = 0
        self.flushes = 0
        self.vfp_skipped = 0
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        for b, s in REGIONS + MMIO:
            uc.mem_map(b, s)
        uc.mem_write(0x60000000, b'\xff' * 0x1000000)
        for k in 'bcdef':
            s = project.fw.section(k)
            uc.mem_write(0x60000000 + s.flash, project.fw.data(k))
        for va, d in project.app.segments:
            uc.mem_write(va, bytes(d))
        uc.mem_write(STOP, b'\xfe\xe7')
        uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._mmio, begin=0x40000000, end=0x423fffff)
        uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._mmio, begin=0xe0000000, end=0xe00fffff)
        uc.hook_add(UC_HOOK_MEM_READ, self._ticks, begin=t.ticks, end=t.ticks + 3)
        uc.hook_add(UC_HOOK_CODE, self._flush_ready, begin=t.lv_flush_wait, end=t.lv_flush_wait)
        uc.hook_add(UC_HOOK_CODE, self._lcd_send, begin=t.lcd_send, end=t.lcd_send)
        self.gram = bytearray(W * H * 2)
        self.stubs = {t.flash_read: self._flash_read, t.flash_erase: self._flash_erase,
                      t.flash_program: self._flash_program, t.boot_check: lambda r: 0, t.audio_wait: lambda r: 0}
        for a in self.stubs:
            uc.hook_add(UC_HOOK_CODE, self._stub, begin=a, end=a)
        self.started = False
        self.stop_ms = None
        self.pressed = 0                              # key mask fed to KEY_SCAN every KEY_PERIOD_MS
        self.keys_on = False
        self.next_key_ms = 0
        self.key_due = False
        self.in_call = False
        self.side = None                              # the A-profile core of _double

    # --- replaced hardware -------------------------------------------------------------------------------------
    def _stub(self, uc, addr, size, ud):
        r = [uc.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        uc.reg_write(UC_ARM_REG_R0, self.stubs[addr](r) & 0xffffffff)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR) | 1)

    def _flash_read(self, r):
        _, off, dst, n = r
        if n:
            self.uc.mem_write(dst, bytes(self.uc.mem_read(0x60000000 + off, n)))
        return 0

    def _flash_erase(self, r):
        self.uc.mem_write(0x60000000 + (r[1] & ~0xfff), b'\xff' * 0x1000)
        return 0

    def _flash_program(self, r):
        _, off, src, n = r
        if n:
            self.uc.mem_write(0x60000000 + off, bytes(self.uc.mem_read(src, n)))
        return 0

    def _bump_ticks(self):
        n = struct.unpack('<I', self.uc.mem_read(self.t.ticks, 4))[0]
        self.uc.mem_write(self.t.ticks, struct.pack('<I', (n + 1) & 0xffffffff))

    def _ticks(self, uc, access, addr, size, value, ud):
        self.tick_reads += 1                          # delay() busy-waits on this counter
        if self.tick_reads % 64 == 0:
            self._bump_ticks()

    def _flush_ready(self, uc, addr, size, ud):
        uc.mem_write(uc.reg_read(UC_ARM_REG_R5) + 0x10, b'\0' * 8)      # flushing, flushing_last
        self.flushes += 1

    def _lcd_send(self, uc, addr, size, ud):
        src = uc.reg_read(UC_ARM_REG_R0)
        x1, y1, x2, y2 = struct.unpack('<4h', uc.mem_read(uc.reg_read(UC_ARM_REG_R1), 8))
        x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, W - 1), min(y2, H - 1)
        w = x2 - x1 + 1
        if w <= 0 or y2 < y1:
            return
        data = bytes(uc.mem_read(src, w * (y2 - y1 + 1) * 2))
        for y in range(y1, y2 + 1):
            o = (y * W + x1) * 2
            self.gram[o:o + w * 2] = data[(y - y1) * w * 2:(y - y1 + 1) * w * 2]

    def _mmio(self, uc, access, addr, size, value, ud):
        a4 = addr & ~3
        if access == UC_MEM_WRITE:
            sh = (addr & 3) * 8
            mask = ((1 << (8 * size)) - 1) << sh
            new = (self.regs.get(a4, 0) & ~mask) | ((value << sh) & mask)
            self.regs[a4] = new
            uc.mem_write(a4, struct.pack('<I', new))
            self.poll.clear()
            return
        v = self.regs.get(a4, 0)
        if a4 == 0xe000e018:                          # SysTick VAL: 0.05 ms per read
            self.systick -= 30000
            if self.systick < 0:
                self.systick &= 0xffffff
                self._bump_ticks()
            v = self.systick
            n = struct.unpack('<I', uc.mem_read(self.t.ticks, 4))[0]
            ms = ((n << 24) + (0x1000000 - self.systick)) // 600000
            uc.mem_write(self.t.lv_tick + 4, struct.pack('<I', ms & 0xffffffff))
            if self.in_call:
                pass
            elif self.stop_ms is not None and ms >= self.stop_ms:
                uc.emu_stop()
            elif self.keys_on and ms >= self.next_key_ms:
                self.key_due = True
                uc.emu_stop()
        elif a4 == 0xe000e010:
            v |= 0x10000
        else:                                         # status polled over and over: alternate so waits end
            k = (uc.reg_read(UC_ARM_REG_PC), a4)
            self.poll[k] += 1
            if self.poll[k] > 20:
                v = 0xffffffff if self.poll[k] & 1 else 0
        uc.mem_write(a4, struct.pack('<I', v & 0xffffffff))

    # --- running -----------------------------------------------------------------------------------------------
    # Stops are decided on emulated time, inside the SysTick hook. unicorn's instruction count is not used:
    # in the home screen's main loop a count-limited run did not come back.
    def now_ms(self):
        return struct.unpack('<I', self.uc.mem_read(self.t.lv_tick + 4, 4))[0]

    def _screen_write(self, uc, access, addr, size, value, ud):
        if (value & 0xff) == self.want and self.stop_ms is None:
            self.stop_ms = self.now_ms() + self.settle_ms

    def run_until(self, wall_s=None):
        """run until emu_stop (stop_ms reached, or the wall-clock limit); the first call starts at __rt_entry"""
        uc = self.uc
        if not self.started:
            uc.reg_write(UC_ARM_REG_SP, 0x20008000)
            uc.reg_write(UC_ARM_REG_LR, STOP | 1)
            pc, self.started = self.t.rt_entry, True
        else:
            pc = uc.reg_read(UC_ARM_REG_PC)
        timer = None
        self.timed_out = False
        if wall_s:
            def expire():
                self.timed_out = True
                uc.emu_stop()
            timer = threading.Timer(wall_s, expire)
            timer.daemon = True
            timer.start()
        try:
            while True:
                self._run(pc)
                if self.key_due and not self.timed_out:   # the PIT tick, taken where the main loop was stopped
                    self.key_due = False
                    # fixed 10 ms grid, like the PIT: a late tick does not push the next ones back
                    self.next_key_ms = max(self.next_key_ms + KEY_PERIOD_MS, self.now_ms() - 5 * KEY_PERIOD_MS)
                    self.call(self.t.key_scan, self.pressed, 0)
                    pc = uc.reg_read(UC_ARM_REG_PC)
                    continue
                break
        finally:
            if timer:
                timer.cancel()

    def call(self, fn, *args):
        """run one firmware function like an interrupt would: on the current stack, registers restored after"""
        uc = self.uc
        ctx = uc.context_save()
        uc.reg_write(UC_ARM_REG_SP, (uc.reg_read(UC_ARM_REG_SP) - 0x400) & ~7)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            uc.reg_write(r, v & 0xffffffff)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        self.in_call = True
        try:
            self._run(fn)
        finally:
            self.in_call = False
            uc.context_restore(ctx)

    def advance(self, ms, wall_s=120):
        """run `ms` more of emulated time (keys scanned every 10 ms)"""
        if not self.keys_on:
            self.keys_on, self.next_key_ms = True, self.now_ms()
        self.stop_ms = self.now_ms() + ms
        self.run_until(wall_s)

    def tap(self, bit, hold_ms=120, after_ms=600):
        """press key `bit` (or several together: a tuple) for hold_ms, release, let the UI react for after_ms"""
        mask = sum(1 << b for b in (bit if isinstance(bit, (tuple, list)) else (bit,)))
        self.pressed |= mask
        self.advance(hold_ms)
        self.pressed &= ~mask
        self.advance(after_ms)

    def turn(self, enc, steps, after_ms=400):
        """encoder `enc` (0..3) by `steps`: the event the quadrature decoder (0xd94c) would post"""
        self.call(self.t.ui_post, 3, enc, 0, steps)
        self.advance(after_ms)

    def _run(self, pc):
        uc = self.uc
        while True:
            try:
                uc.emu_start(pc | 1, STOP)
                return
            except UcError as ex:
                pc = uc.reg_read(UC_ARM_REG_PC)
                hw = struct.unpack('<H', uc.mem_read(pc, 2))[0]
                # unicorn's M7 lacks double-precision VFP
                if ex.errno == UC_ERR_INSN_INVALID and (hw & 0xee00) == 0xee00:
                    if not self._double(pc):
                        self.vfp_skipped += 1
                    self._next_in_it_block()
                    pc += 4
                    continue
                raise RuntimeError('emulation stopped at %#x: %s' % (pc, ex))

    def _next_in_it_block(self):
        """ITSTATE past the instruction run or skipped here, as the core would: else the IT block reaches one further"""
        psr = self.uc.reg_read(UC_ARM_REG_XPSR)
        it = (psr >> 25 & 3) | (psr >> 8 & 0xfc)
        if it:
            it = 0 if not it & 7 else (it & 0xe0) | (it << 1 & 0x1f)
            self.uc.reg_write(UC_ARM_REG_XPSR, (psr & ~0x0600fc00) | (it & 3) << 25 | (it & 0xfc) << 8)

    def _double(self, pc):
        """the VFP data-processing instruction at pc (registers only) on the side core; False if it refuses it too"""
        code = bytes(self.uc.mem_read(pc, 4))
        if code[1] != 0xee:                           # not a load, a store or another coprocessor's
            return False
        if self.side is None:
            self.side = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
            self.side.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
            self.side.mem_map(0, 0x1000)
            self.side.reg_write(UC_ARM_REG_C1_C0_2, self.side.reg_read(UC_ARM_REG_C1_C0_2) | 0xf << 20)
            self.side.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
        regs = [UC_ARM_REG_D0 + n for n in range(16)] + [UC_ARM_REG_FPSCR] + \
               [getattr(arm_const, 'UC_ARM_REG_R%d' % n) for n in range(13)]
        self.side.mem_write(0, code)
        self.side.ctl_remove_cache(0, 0x1000)
        for r in regs:
            self.side.reg_write(r, self.uc.reg_read(r))
        try:
            self.side.emu_start(1, 4)
        except UcError:
            return False
        for r in regs:
            self.uc.reg_write(r, self.side.reg_read(r))
        return True

    def screen(self):
        return self.uc.mem_read(self.t.screen, 1)[0]

    def run_to(self, screen=1, settle_ms=1500, wall_s=300):
        """boot until `screen` is entered, then `settle_ms` more of emulated time so it is drawn"""
        self.want, self.settle_ms, self.stop_ms = screen, settle_ms, None
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._screen_write, begin=self.t.screen, end=self.t.screen)
        self.run_until(wall_s)
        if self.stop_ms is None or self.now_ms() < self.stop_ms:
            raise RuntimeError('screen %#x not shown within %d s of emulation (now %#x, %d ms emulated)' % (
                screen, wall_s, self.screen(), self.now_ms()))

    # --- output ------------------------------------------------------------------------------------------------
    def rgb(self):
        """the screen (the emulated LCD memory) as 320x240 RGB bytes"""
        out = bytearray(W * H * 3)
        for i, p in enumerate(struct.unpack('<%dH' % (W * H), bytes(self.gram))):
            out[3 * i] = (p >> 11) << 3
            out[3 * i + 1] = ((p >> 5) & 63) << 2
            out[3 * i + 2] = (p & 31) << 3
        return bytes(out)

    def png(self, path, scale=1):
        rgb = self.rgb()
        w, h = W * scale, H * scale
        rows = []
        for y in range(H):
            line = rgb[y * W * 3:(y + 1) * W * 3]
            if scale > 1:
                line = b''.join(line[i:i + 3] * scale for i in range(0, len(line), 3))
            rows += [b'\0' + line] * scale

        def chunk(t, b):
            return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b))
        with open(path, 'wb') as f:
            f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) +
                    chunk(b'IDAT', zlib.compress(b''.join(rows), 6)) + chunk(b'IEND', b''))
