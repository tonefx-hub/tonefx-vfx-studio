"""One GP-150 / GP-180 firmware image, opened for effect work: container, app, menu windows, effect library.

The GP-180 V1.1.1 firmware shares the GP-150's DSP side byte for byte: sections c/d/e (the effect library, the
cabinet bank) are identical, the 12 menu windows are the same, and the app's loader and Init/Process trampolines are the
same code (moved by amounts that differ from one place to another, with their RAM literals shifted). A module linked for one runs on
the other. The patches that edit the app's code at fixed addresses need those addresses per model: VFX has them for both
(core/targets.py); the free chain and the C screens are still GP-150 only."""
from . import htfw, targets
from .app import App
from .library import Library, MENUS

LIB_SECTION = 'd'
APP_SECTION = 'b'

MODELS = ('GP-150', 'GP-180')            # HTFW model names this package opens
PATCHABLE = ('GP-150',)                  # models whose app code the chain / screen patches were mapped on (VFX: core/targets.py)

# extension point for custom-firmware packages (see core/library.py): (applies(library), install(project, section b,
# library) -> section b), run in registration order when an image is built
app_patches = []


class GP150:
    def __init__(self, blob):
        self.fw = htfw.Firmware(blob)
        if self.fw.model not in MODELS:
            raise ValueError('this is a %s image; the tools open %s' % (self.fw.model, ' and '.join(MODELS)))
        self.model = self.fw.model
        self.app = App(self.fw.data(APP_SECTION), flash_base=self.fw.section(APP_SECTION).flash)
        self.library = Library(self.fw.data(LIB_SECTION))
        self.windows_at, self.windows = self.app.find_windows(self.library)
        self.flash_room = self.fw.flash_limit(LIB_SECTION)

    @classmethod
    def open(cls, path):
        with open(path, 'rb') as f:
            return cls(f.read())

    def validate(self, library=None, force_lengths=False):
        return (library or self.library).validate(self.windows, self.flash_room, force_lengths)

    def build(self, library=None, force_lengths=False):
        """a flashable image with `library` as section d; refuses anything validate() calls an error"""
        lib = library or self.library
        err, warn = self.validate(lib, force_lengths)
        if err:
            raise ValueError('library refused:\n  ' + '\n  '.join(err))
        sections = {LIB_SECTION: lib.pack()}
        patches = [install for applies, install in app_patches if applies(lib)]
        vfx_slots = getattr(lib, 'vfx_slots', False)
        if self.model not in PATCHABLE and patches:
            raise ValueError('custom-firmware effects patch the %s app at fixed addresses; they are not mapped '
                             'for the %s' % (PATCHABLE[0], self.model))
        nam_slots = getattr(lib, 'nam_slots', 0)
        if vfx_slots:
            targets.for_project(self)                 # refuses a model / version whose app is not mapped
        if nam_slots:                                 # more NAM slots; before the VFX hook, which reads the count from the app
            from fw_vfx import namslots
            sections[APP_SECTION] = namslots.install(self, sections.get(APP_SECTION, self.fw.data(APP_SECTION)), nam_slots)
        for install in patches:
            sections[APP_SECTION] = install(self, sections.get(APP_SECTION, self.fw.data(APP_SECTION)), lib)
        if vfx_slots:                                 # VFX: the boot hook that adds the guests to the lists (after those above)
            from fw_vfx import listext
            sections[APP_SECTION], _ = listext.install(self, sections.get(APP_SECTION, self.fw.data(APP_SECTION)))
        return self.fw.build(sections), warn

    def window(self, menu):
        return self.windows[menu]

    def summary(self):
        lines = [self.fw.describe(),
                 'app %s  menu window table at %#x  library %#x bytes (flash room %#x, RAM copy < %#x)' % (
                     self.app.version, self.windows_at, len(self.library.original), self.flash_room, 0x200000)]
        for w in self.windows:
            row = self.library.menus[w.menu]
            big = max((len(e.code) for e in row), default=0)
            lines.append('  %2d %-4s %3d effects  code %#07x cap %#07x (largest %#06x)  ocram %#010x+%#07x  '
                         'sdram %#010x+%#08x' % (w.menu, MENUS[w.menu], len(row), w.code, w.code_cap, big,
                                                w.iram, w.iram_size, w.sram, w.sram_size))
        return '\n'.join(lines)
