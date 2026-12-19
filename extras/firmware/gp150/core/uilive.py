"""The pedal's interface, emulated and interactive: a Tk window over UiEmu (python -m core ui-live).

The emulator runs in a thread, paced to the wall clock (it is 6-50x faster than real time once booted), and the
window redraws the emulated LCD when a flush changed it. Keys are held for as long as the key / button is held,
so long presses (1.5 s stomp mode, 2.5 s) work as on the pedal. Encoders post the event the quadrature decoder
would post. With --screen-c, F5 rebuilds the C screen and boots again: edit, F5, look.

With --recipe, the image is built from the firmware and a recipe (e.g. examples/cadeia-matribox.json) at every
start / F5. The panel on the right shows the effect loaded in each of the 12 blocks, where it came from when it is
a shared entry of the Matribox-style chain, and whether the window holds exactly what it should (LoadWatch).
"""
import collections
import os
import queue
import struct
import threading
import time
import tkinter as tk
from tkinter import filedialog

from . import targets, uiemu
from .library import MENUS
from .project import GP150

try:
    import numpy as np
except ImportError:                                   # works without it, just with a slower redraw
    np = None

SLICE_MS = 20                                         # emulated time per step of the pacing loop
FRAME_MS = 33
MIN_HOLD_MS = 100                                     # a key stays down at least this long in EMULATED time (a tap shorter than the firmware's key debounce is lost)
MIN_GAP_MS = 40                                       # and stays up this long before the next press of the same key
REDRAW_EVERY = 8                                      # frames: redraw even if no flush was counted (a stale frame cannot stay)
# keyboard -> key bits (several bits = pressed together)
KEYMAP = {'Left': (8,), 'Right': (9,), 'space': (8, 9),
          '0': (0,), '1': (1,), '2': (2,), '3': (3,), '4': (4,), '5': (5,), '7': (10,), '8': (11,), '9': (12,)}
# keyboard -> (encoder, steps)
ENCMAP = {'q': (0, -1), 'w': (0, 1), 'e': (1, -1), 'r': (1, 1), 't': (2, -1), 'y': (2, 1), 'u': (3, -1), 'i': (3, 1)}
# what each key does on the pedal (docs/telas.md, the app's key handlers); 1 (BT?) and 11/12 have no confirmed name
KEYNAME = {0: '0 Drum', 1: '1', 2: '2 Global', 3: '3 Salvar', 4: '4 Edit', 5: '5 Voltar'}
HELP = ('<-/-> pés A/B   espaço: os dois   0-5 (Drum 0, Global 2, Salvar 3, Edit 4, Voltar 5), 7/8/9: teclas 10/11/12   '
        'q/w e/r t/y u/i: encoders 0-3 (0 = Param)   roda: encoder 0 (shift: 1)   clique na tela: tecla Param (10)   '
        's: PNG   F5: reiniciar')
# GP-180: what each key bit did when pressed on the emulated home screen (fw_vfx/docs/gp180.md); the footswitches are not identified
KEYNAME_180 = {0: 'NR', 1: 'PRE', 2: 'WAH', 3: 'DST', 4: 'AMP', 5: 'CAB', 6: 'EQ', 7: 'MOD', 8: 'DLY', 9: 'RVB', 12: 'Global', 13: 'Salvar',
               16: 'Edit'}
KEYMAP_180 = {str(i): (i,) for i in range(10)}
HELP_180 = ('0-9: teclas dos blocos (NR PRE WAH DST AMP CAB EQ MOD DLY RVB)   q/w e/r t/y u/i: encoders 0-3 (2 = Effect)   '
            'roda: encoder 0 (shift: 1)   s: PNG   F5: reiniciar   Pés da GP-180 não identificados: "tecla N"')


class LoadWatch:
    """every call of the library loader (0x410c), checked: the window must hold the entry's code as the loader and
    the chain hook leave it - the module itself for a menu's own effect, reloc.relocate() for a shared entry
    (core.chain). blocks[menu] = (name, origin menu or None, ok, detail) for the panel."""

    def __init__(self, project, uc):
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
        try:
            from fw_free_chain import chain
        except ImportError:                           # optional package
            chain = None
        self.p, self.uc, self.chain = project, uc, chain
        self.t = targets.for_project(project)
        self.src_menu = {w.code: w.menu for w in project.windows}     # a shared entry's origin, by its source window
        self.pending, self.expected = [], {}
        self.blocks = [None] * 12
        self.log = collections.deque(maxlen=6)
        self.loads = 0
        uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: self.pending.append(
            (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1))), begin=self.t.lib_load, end=self.t.lib_load)

    def _window(self, d):
        """the window the app's table gives menu d now (the chain hook rewrites it per preset)"""
        from .app import Window
        raw = bytes(self.uc.mem_read(self.p.windows_at + 24 * d, 24))
        return Window(d, *struct.unpack('<6I', raw))

    def _expect(self, d, k, w):
        """(code, const, init, process, origin) window w of menu d must hold after loading entry k"""
        key = (d, k, w.code, w.iram, w.sram)
        if key not in self.expected:
            from . import reloc
            e = self.p.library.menus[d][k]
            if self.chain and isinstance(e, self.chain.Shared):
                src = e.src_window()
                new = reloc.relocate(e.base, src, w, reloc.analyze(e.base, src), reloc.straight(e.base, src, w))
                origin = self.src_menu.get(e.src[0])
                self.expected[key] = (new.code, new.const, new.init, new.process, None if origin == d else origin)
            else:
                self.expected[key] = (e.code, e.const, e.init, e.process, None)
        return self.expected[key]

    def check(self):
        """called by the emulator thread between slices (each load has finished by then)"""
        while self.pending:
            d, k = self.pending.pop(0)
            row = self.p.library.menus[d] if d < 12 else []
            if k >= len(row):
                k = 0                                 # the loader falls back to the first entry
            e = row[k]
            w, uc = self._window(d), self.uc
            hdr = struct.unpack('<I', bytes(uc.mem_read(self.t.loaded_hdr + 4 * d, 4)))[0]
            if not hdr:                               # the loader refused it: no memory left in the pools
                self.blocks[d] = (e.name, None, False, 'sem memória: bypass')
                self.loads += 1
                self.log.appendleft('✗ %s: %s (sem memória, bypass)' % (MENUS[d], e.name))
                continue
            code, const, init, process, origin = self._expect(d, k, w)
            probs = []
            if bytes(uc.mem_read(w.code, len(code))) != code:
                probs.append('código')
            if const and bytes(uc.mem_read(w.sram, len(const))) != const:
                probs.append('constantes')
            if struct.unpack('<2I', bytes(uc.mem_read(hdr + 0x1c, 8))) != (init, process):
                probs.append('Init/Process')
            ok = not probs
            self.blocks[d] = (e.name, origin, ok, ', '.join(probs))
            self.loads += 1
            self.log.appendleft('%s %s: %s%s' % ('✓' if ok else '✗', MENUS[d], e.name,
                                                 (' (de %s, relocado)' % MENUS[origin]) if origin is not None else ''))


class Emulator(threading.Thread):
    """owns the UiEmu: builds the image (build() -> (bytes, note)), boots it, then advances it in step with the
    wall clock, runs queued commands and checks every effect the app loads (LoadWatch)"""

    def __init__(self, build, screen=1, stomp=False, nam=None):
        super().__init__(daemon=True)
        self.build, self.screen, self.stomp = build, screen, stomp
        self.nam = nam or {}                          # VFX: {NAM slot: (.vfx bytes, name)} the emulated NAM slots hold
        self.vfx = None
        self.cmds = queue.Queue()
        self.u = None
        self.watch = None
        self.note = ''
        self.status = 'build...'
        self.error = None
        self.stop = False
        self.pressed = 0                              # what the window holds now (wall clock)
        self.eff = 0                                  # what the firmware is shown: the same, stretched to MIN_HOLD_MS / MIN_GAP_MS of emulated time
        self.latch = 0                                # keys pressed since the last look, even if already released (a quick tap between two looks)
        self.since = [0.0] * 16                       # emulated time of the last change of each key

    def key_mask(self, now):
        for b in range(16):
            bit = 1 << b
            have = bool(self.eff & bit)
            if have:
                self.latch &= ~bit                    # only a press while it is up is latched
            want = bool((self.pressed | self.latch) & bit)
            if want and not have and now - self.since[b] >= MIN_GAP_MS:
                self.eff |= bit
                self.latch &= ~bit
                self.since[b] = now
            elif have and not want and now - self.since[b] >= MIN_HOLD_MS:
                self.eff &= ~bit
                self.since[b] = now
        return self.eff

    def run(self):
        try:
            t = time.time()
            image, self.note = self.build()
            self.status = 'boot...'
            p = GP150(image)
            u = uiemu.UiEmu(p)
            self.watch = LoadWatch(p, u.uc)
            if self.nam:
                from fw_vfx.emu import NamSlots
                self.vfx = NamSlots(u, self.nam)
                self.vfx.install()
                self.vfx.load()                       # before the boot too: the v5 hook (fw_vfx/listext.c) reads the slots in lib_init
            u.run_to(self.screen, settle_ms=300)
            if self.vfx:
                self.vfx.load()
            if self.stomp:                            # the pedal's own gesture: foot B held 2 s on the home screen (docs/controles.md)
                u.tap(9, hold_ms=2000, after_ms=500)
            self.watch.check()
            self.status = 'pronto em %.1f s' % (time.time() - t)
            self.u = u
            wall0, emu0 = time.time(), u.now_ms()
            while not self.stop:
                while not self.cmds.empty():
                    fn, args = self.cmds.get()
                    fn(u, *args)
                u.pressed = self.key_mask(u.now_ms())
                ahead = (u.now_ms() - emu0) - (time.time() - wall0) * 1000
                if ahead > 0:
                    time.sleep(min(ahead, 50) / 1000)
                    continue
                if ahead < -500:                      # fell behind (a heavy redraw): do not try to catch up
                    wall0, emu0 = time.time(), u.now_ms()
                u.advance(SLICE_MS)
                self.watch.check()
        except Exception as ex:                       # shown in the window, and in the console with the emulated CPU's state
            import traceback
            traceback.print_exc()
            try:
                from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP
                uc = self.u.uc
                print('emulated pc=%#x lr=%#x sp=%#x' % (uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR), uc.reg_read(UC_ARM_REG_SP)), flush=True)
                import struct
                from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
                r = [uc.reg_read(x) for x in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
                print('r0-r3 = %s' % ' '.join('%#x' % v for v in r), flush=True)
                try:
                    print('obj = %s' % bytes(uc.mem_read(r[0] & ~3, 16)).hex(), flush=True)
                except Exception:
                    pass
                sp = uc.reg_read(UC_ARM_REG_SP)
                raw = bytes(uc.mem_read(sp, 0x200))
                print('stack code addresses: %s' % ' '.join('%#x' % w for w in struct.unpack('<128I', raw) if 0x1000 <= (w & ~1) < self.u.t.itcm_end and w & 1), flush=True)
            except Exception:
                pass
            self.error = '%s: %s' % (type(ex).__name__, ex)

    def turn(self, enc, steps):
        self.cmds.put((lambda u, e, s: u.call(u.t.ui_post, 3, e, 0, s), (enc, steps)))


def frame_ppm(gram, scale):
    if np is not None:
        p = np.frombuffer(bytes(gram), '<u2').reshape(uiemu.H, uiemu.W)
        rgb = np.dstack((((p >> 11) & 31) << 3, ((p >> 5) & 63) << 2, (p & 31) << 3)).astype(np.uint8)
        if scale > 1:
            rgb = rgb.repeat(scale, 0).repeat(scale, 1)
        data = rgb.tobytes()
    else:
        out = bytearray(uiemu.W * uiemu.H * 3)
        for i, v in enumerate(struct.unpack('<%dH' % (uiemu.W * uiemu.H), bytes(gram))):
            out[3 * i:3 * i + 3] = bytes(((v >> 11) << 3, ((v >> 5) & 63) << 2, (v & 31) << 3))
        data, scale = bytes(out), 1                   # Tk zooms instead
    return b'P6 %d %d 255\n' % (uiemu.W * scale, uiemu.H * scale) + data


class Window:
    def __init__(self, fw, screen_c=None, screen_id=0x0a, scale=2, screen=1, recipe=None, stomp=False, nam=None):
        self.fw, self.screen_c, self.screen_id, self.scale, self.screen = fw, screen_c, screen_id, scale, screen
        self.nam = nam
        self.stomp = stomp
        self.recipe = recipe
        with open(fw, 'rb') as f:                      # the key panel is the model's of the file opened first
            self.model = GP150(f.read()).model
        self.keymap = KEYMAP_180 if self.model == 'GP-180' else KEYMAP
        self.root = tk.Tk()
        self.root.title('%s UI - %s' % (self.model, os.path.basename(fw)))
        self.root.configure(bg='#202020')
        w, h = uiemu.W * scale, uiemu.H * scale
        self.canvas = tk.Canvas(self.root, width=w, height=h, bg='black', highlightthickness=0)
        self.canvas.grid(row=0, column=0, columnspan=2, padx=8, pady=(8, 2))
        self.img = None
        self.img_id = self.canvas.create_image(0, 0, anchor='nw')
        self.msg_bg = self.canvas.create_rectangle(0, 0, 0, 0, fill='#16324d', outline='#6fb1ff', width=2, state='hidden')     # a box behind the message: it is not the pedal's screen
        self.msg_id = self.canvas.create_text(w // 2, h // 2, fill='#ffffff', font=('Sans', 26, 'bold'), width=w - 40, justify='center')

        pads = tk.Frame(self.root, bg='#202020')
        pads.grid(row=2, column=0, columnspan=2, sticky='ew', padx=8, pady=(4, 0))
        gp150 = self.model == 'GP-150'
        if not gp150:
            for i, bit in enumerate(targets.of(self.model).key_bits):
                b = tk.Button(pads, text=KEYNAME_180.get(bit, 'tecla %d' % bit), width=7)
                b.grid(row=i // 8, column=i % 8, padx=2, pady=2, sticky='ew')
                self._hold(b, (bit,))
        for i, (label, bits) in enumerate((('Pé A', (8,)), ('A + B', (8, 9)), ('Pé B', (9,))) if gp150 else ()):
            b = tk.Button(pads, text=label, width=12, height=2)
            b.grid(row=0, column=i * 2, columnspan=2, padx=3, pady=3, sticky='ew')
            self._hold(b, bits)
        for i, bit in enumerate((0, 1, 2, 3, 4, 5) if gp150 else ()):
            b = tk.Button(pads, text=KEYNAME[bit], width=8)
            b.grid(row=1, column=i, padx=2, pady=2, sticky='ew')
            self._hold(b, (bit,))
        # the PARAM key (bit 10) and, on the same line beside it, the PARAM encoder (encoder 0: turn = - / +)
        if gp150:
            b = tk.Button(pads, text='Param', width=6)
            b.grid(row=2, column=0, padx=2, pady=2, sticky='ew')
            self._hold(b, (10,))
        param = tk.Frame(pads, bg='#202020')
        param.grid(row=2 if gp150 else 4, column=1, columnspan=2, padx=2, pady=2, sticky='ew')
        tk.Button(param, text='-', width=2, command=lambda: self.emu.turn(0, -1)).pack(side='left')
        tk.Label(param, text='Param', fg='#ccc', bg='#202020').pack(side='left', padx=4)
        tk.Button(param, text='+', width=2, command=lambda: self.emu.turn(0, 1)).pack(side='left')
        for i, bit in enumerate((11, 12) if gp150 else ()):
            b = tk.Button(pads, text='tecla %d' % bit, width=6)
            b.grid(row=2, column=3 + i, padx=2, pady=2, sticky='ew')
            self._hold(b, (bit,))
        # encoders 1-3 right under the screen, one under each of its three columns (the pedal's own layout)
        encs = tk.Frame(self.root, bg='#202020')
        encs.grid(row=1, column=0, columnspan=2, sticky='ew', padx=8)
        for e in range(1, 4):
            encs.columnconfigure(e - 1, weight=1, uniform='enc')
            cell = tk.Frame(encs, bg='#202020')
            cell.grid(row=0, column=e - 1, pady=(0, 2))
            tk.Button(cell, text='-', width=3, command=lambda e=e: self.emu.turn(e, -1)).pack(side='left')
            tk.Label(cell, text='enc %d' % e, fg='#ccc', bg='#202020').pack(side='left', padx=6)
            tk.Button(cell, text='+', width=3, command=lambda e=e: self.emu.turn(e, 1)).pack(side='left')
        bar = tk.Frame(self.root, bg='#202020')
        bar.grid(row=3, column=0, columnspan=2, sticky='ew', padx=8, pady=(4, 8))
        tk.Button(bar, text='PNG', command=self.shot).pack(side='left')
        tk.Button(bar, text='Reiniciar (F5)', command=self.restart).pack(side='left', padx=4)
        tk.Button(bar, text='Abrir...', command=self.open).pack(side='left')
        self.status = tk.Label(bar, fg='#9cf', bg='#202020', anchor='w')
        self.status.pack(side='left', padx=8, fill='x', expand=True)
        tk.Label(self.root, text=HELP if gp150 else HELP_180, fg='#888', bg='#202020', wraplength=w, justify='left').grid(
            row=4, column=0, columnspan=2, padx=8, pady=(0, 8), sticky='w')

        side = tk.Frame(self.root, bg='#202020')            # the chain: what each block has loaded, checked
        side.grid(row=0, column=2, rowspan=5, sticky='ns', padx=(0, 8), pady=8)
        tk.Label(side, text='Cadeia (efeito carregado em cada bloco)', fg='#ccc', bg='#202020',
                 font=('Sans', 10, 'bold')).pack(anchor='w')
        self.block_lbl = []
        for m in range(12):
            lb = tk.Label(side, text='%-4s —' % MENUS[m], fg='#888', bg='#202020', font=('Monospace', 10), anchor='w',
                          width=36)
            lb.pack(anchor='w')
            self.block_lbl.append(lb)
        tk.Label(side, text='Cargas do loader', fg='#ccc', bg='#202020', font=('Sans', 10, 'bold')).pack(
            anchor='w', pady=(10, 0))
        self.log_lbl = tk.Label(side, text='', fg='#9cf', bg='#202020', font=('Monospace', 9), justify='left',
                                anchor='nw', width=40, height=7)
        self.log_lbl.pack(anchor='w')
        self.panel_loads = -1

        self.held = {}                                # source -> bits, for keys and buttons held now
        if gp150:
            self._hold(self.canvas, (10,))            # a click on the screen is the PARAM key (held while the button is)
        self.release_jobs = {}
        self.root.bind('<KeyPress>', self.key_down)
        self.root.bind('<KeyRelease>', self.key_up)
        self.root.bind('<F5>', lambda e: self.restart())
        self.canvas.bind('<MouseWheel>', lambda e: self.emu.turn(1 if e.state & 1 else 0, 1 if e.delta > 0 else -1))
        self.canvas.bind('<Button-4>', lambda e: self.emu.turn(1 if e.state & 1 else 0, 1))
        self.canvas.bind('<Button-5>', lambda e: self.emu.turn(1 if e.state & 1 else 0, -1))
        self.emu = None
        self.flushes = -1
        self.restart()
        self.root.after(FRAME_MS, self.redraw)

    # --- image -----------------------------------------------------------------------------------------------
    def build(self):
        """runs in the emulator thread (a recipe with free-chain takes ~20 s)"""
        with open(self.fw, 'rb') as f:
            img = f.read()
        notes = []
        if self.recipe:
            from . import recipe
            p = GP150(img)
            lib, log, warn = recipe.apply(p.library, recipe.load(self.recipe), project=p)
            img, w2 = p.build(lib)
            for line in log + warn + w2:
                print(line)
            notes.append(os.path.basename(self.recipe))
        if self.screen_c:
            from . import screens
            img, info = screens.build(GP150(img), self.screen_c, self.screen_id, log=lambda s: None)
            notes.append('%s: %d bytes em %#x' % (os.path.basename(self.screen_c), info['size'], info['org']))
        return img, '   '.join(notes)

    def message(self, text, error=False):
        """the status text over the screen (build..., boot..., parou): big, on a box of its own so it is not mistaken for what the pedal draws; '' hides it"""
        self.canvas.itemconfigure(self.msg_id, text=text, fill='#ffd0d0' if error else '#ffffff')
        if not text:
            self.canvas.itemconfigure(self.msg_bg, state='hidden')
            return
        x0, y0, x1, y1 = self.canvas.bbox(self.msg_id)
        self.canvas.coords(self.msg_bg, x0 - 18, y0 - 12, x1 + 18, y1 + 12)
        self.canvas.itemconfigure(self.msg_bg, state='normal', fill='#5a1a1a' if error else '#16324d', outline='#ff8080' if error else '#6fb1ff')
        self.canvas.tag_raise(self.msg_bg)
        self.canvas.tag_raise(self.msg_id)

    def restart(self):
        if self.emu:
            self.emu.stop = True
        self.flushes = -1
        self.panel_loads = -1
        self.message('build...' if self.recipe or self.screen_c else 'boot...')
        self.emu = Emulator(self.build, self.screen, self.stomp, self.nam)
        self.emu.start()

    def open(self):
        path = filedialog.askopenfilename(filetypes=[('firmware', '*.bin'), ('receita', '*.json'), ('C screen', '*.c'),
                                                     ('all', '*')])
        if not path:
            return
        if path.endswith('.c'):
            self.screen_c = path
        elif path.endswith('.json'):
            self.recipe = path
        else:
            self.fw = path
            self.root.title('%s UI - %s' % (self.model, os.path.basename(path)))
        self.restart()

    def shot(self):
        if not (self.emu and self.emu.u):
            return
        path = filedialog.asksaveasfilename(defaultextension='.png', initialfile='gp150-ui.png')
        if path:
            self.emu.u.png(path, scale=self.scale)

    # --- input -----------------------------------------------------------------------------------------------
    def _apply(self):
        if self.emu:
            m = 0
            for bits in self.held.values():
                for b in bits:
                    m |= 1 << b
            self.emu.pressed = m
            self.emu.latch |= m

    def _hold(self, button, bits):
        button.bind('<ButtonPress-1>', lambda e: (self.held.__setitem__(button, bits), self._apply()))
        button.bind('<ButtonRelease-1>', lambda e: (self.held.pop(button, None), self._apply()))

    def key_down(self, e):
        k = e.keysym if e.keysym in self.keymap or e.keysym in ENCMAP else e.char
        job = self.release_jobs.pop(k, None)
        if job:                                       # X11 auto-repeat sends release+press: still held
            self.root.after_cancel(job)
        if k in self.keymap:
            self.held[k] = self.keymap[k]
            self._apply()
        elif k in ENCMAP and self.emu:
            self.emu.turn(*ENCMAP[k])
        elif k == 's':
            self.shot()

    def key_up(self, e):
        k = e.keysym if e.keysym in self.keymap else e.char
        if k in self.keymap:
            self.release_jobs[k] = self.root.after(40, lambda: (self.held.pop(k, None),
                                                                 self.release_jobs.pop(k, None), self._apply()))

    # --- output ----------------------------------------------------------------------------------------------
    def redraw(self):
        emu = self.emu
        if emu and emu.watch and emu.watch.loads != self.panel_loads:
            self.panel_loads = emu.watch.loads
            for m, lb in enumerate(self.block_lbl):
                b = emu.watch.blocks[m]
                if b is None:
                    lb.configure(text='%-4s —' % MENUS[m], fg='#888')
                    continue
                name, origin, ok, detail = b
                text = '%-4s %s %-15s %s' % (MENUS[m], '✓' if ok else '✗', name,
                                             ('← ' + MENUS[origin]) if origin is not None else '')
                if not ok:
                    text += '  (%s difere)' % detail
                lb.configure(text=text, fg='#f88' if not ok else ('#fd6' if origin is not None else '#ccc'))
            self.log_lbl.configure(text='\n'.join(emu.watch.log))
        if emu and emu.error:
            self.message('parou', error=True)
            self.status.configure(text=emu.error[:200], fg='#f88')
        elif emu and not emu.u:
            self.status.configure(fg='#9cf', text=emu.status)
        elif emu and emu.u:
            u = emu.u
            self.frames = getattr(self, 'frames', 0) + 1
            if u.flushes != self.flushes or self.frames % REDRAW_EVERY == 0:
                self.flushes = u.flushes
                self.img = tk.PhotoImage(data=frame_ppm(u.gram, self.scale if np is not None else 1), format='PPM')
                if np is None and self.scale > 1:
                    self.img = self.img.zoom(self.scale)
                self.canvas.itemconfigure(self.img_id, image=self.img)
                self.message('')
            keys = '+'.join(str(b) for b in range(16) if emu.eff >> b & 1)
            self.status.configure(fg='#9cf', text='tela %#04x   %.1f s   %s   %s%s' % (
                u.screen(), u.now_ms() / 1000, emu.status, ('teclas ' + keys) if keys else '',
                ('   ' + emu.note) if emu.note else ''))
        self.root.after(FRAME_MS, self.redraw)

    def run(self):
        self.root.mainloop()
        if self.emu:
            self.emu.stop = True
