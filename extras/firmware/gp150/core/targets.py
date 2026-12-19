"""The app addresses that change from one model to another: the one table that VFX (fw_vfx/listext.py, listext.c, emu.py), the UI
emulator (uiemu.py, uilive.py) and their tests read. How each address was found on the GP-180, and the evidence: fw_vfx/docs/gp180.md;
`python -m fw_vfx.locate GP150.bin GP180.bin --check` finds them again and compares.

Code addresses are even (the thumb bit is added where they are called). The names are fw_vfx/locate.py's.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    model: str
    version: str                  # HTFW version of the image these addresses belong to
    app_version: str              # the label inside section b
    vfx_on_device: bool           # vfx-slots proven on the pedal itself; fx-studio only builds .vfx files for such a model

    # --- the VFX hook and what listext.c calls ---------------------------------------------------------------------------------------
    lib_init: int                 # library init(dst, max, src): the hook replaces its first 8 bytes
    lib_init_call: int            # its one caller, in the boot
    l_ptr: int                    # RAM: L, the library copy; L+0x14 menus, L+0x18+4m the table of menu m
    nam_ptr: int                  # NAM slot 1..20 -> the .vfx in the XIP flash
    snap_ptr: int                 # SnapTone slot 1..100 -> its 4 KB block
    nam_name: int                 # NAM slot -> name
    midi_route: int               # router of the 0x10xx commands
    midi_table: int               # its handler table (entry 0, commands 0x100x, is empty in the factory app)
    app_malloc: int
    app_free: int
    app_reply: int                # send a reply (buffer, length, kind)

    # --- what the version 5 commands call: 0x1000 stores a slot, 0x1003 reports them -------------------------------------------------
    nam_store: int                # (NAM slot, name, data, length) -> 0 once written
    snap_store: int               # (SnapTone slot, name, data, length) -> 0 once written; it takes slot 0 too: check before
    nam_empty: int                # NAM slot -> 1 if empty
    snap_empty: int               # SnapTone slot -> 1 if empty
    snap_name: int                # (SnapTone slot, buffer, size) -> name
    state_lock: int               # -> key; the app takes it around the preset load flags it sets after storing a slot
    state_unlock: int             # (key)

    # --- the restart command: the app's own shutdown sequence before a reset, copied in listext.c ---------------------------------------
    enter_update: int             # command 0x0070, only read: the install checks the sequence against it
    delay_ms: int                 # task delay
    periph_1d: int                # the peripheral messages of the sequence, named by their number (argument 0)
    periph_on: int                # state read: whether 0x0d and 0x0c are sent
    periph_0d: int
    periph_0c: int
    periph_0e: int                # no argument
    restart_base: int             # RAM: +0 a float and +0x22..0x24 flags cleared; the reset request is the u16 at +RESTART_OFF
    restart_buf: int              # RAM: RESTART_BUF_SIZE bytes cleared, then +2 and +3 set to 0xff

    # --- the readers of the lists and the preset load ---------------------------------------------------------------------------------
    lib_count: int
    lib_get: int
    lib_load: int
    lib_find: int                 # index of an fxid (the preset load)
    lib_set: int                  # set the effect of a block (encoder 2)
    preset_load: int
    preset_state: int             # RAM: +0xfef = load requested
    preset: int                   # RAM: the active preset; +0x19ee+m index, +0x1a38+60m knobs
    loaded_hdr: int               # RAM: the loaded entry of each menu

    # --- the UI emulator -----------------------------------------------------------------------------------------------------------------
    rt_entry: int
    lcd_send: int
    ticks: int                    # RAM: SysTick overflow counter
    screen: int                   # RAM: current screen id
    flash_read: int
    flash_erase: int
    flash_program: int
    boot_check: int
    audio_wait: int
    key_scan: int
    ui_post: int
    lv_flush_wait: int
    lv_tick_inc: int
    lv_tick: int                  # RAM: LVGL tick state, the milliseconds at +4
    key_bits: tuple               # pressed-key bits the app's key scan reads (docs/controles.md for the GP-150's names)
    itcm_end: int                 # end of the app's ITCM image

    # first bytes of every function listext.c calls or patches around: an app that differs is refused, never patched
    guards: tuple = ()

    # --- VFX values that are the same in both so far, kept here so that one model can change them ----------------------------------------
    area: int = 0x81D00000        # 1 MB of SDRAM with no reference in the app and not written in emulation (fw_vfx/docs)
    area_end: int = 0x81E00000

    @property
    def lib_set_resume(self):     # where lib_set_orig goes on (listext.c: the NS capture hides the slots that hold effects)
        return self.lib_set + 8

    @property
    def nam_resume(self):         # where nam_orig goes on: after the 8 bytes the guard hook replaced (listext.c)
        return self.nam_ptr + 8

    @property
    def snap_resume(self):
        return self.snap_ptr + 8

    @property
    def lib_resume(self):         # where lib_orig goes on: after push.w / ldr r5 / mov.w ip
        return self.lib_init + 0xA

    @property
    def hook_orig(self):          # push.w {r4-r10,lr} / ldr r5,[pc,#0x110] (= l_ptr) / mov.w ip,#0
        return bytes.fromhex('2de9f047444d4ff0000c')


def _guards(**at):
    """((name, hex of the first bytes), ...)"""
    return tuple((k, bytes.fromhex(v)) for k, v in at.items())


# the first bytes are equal in both apps (no branch or pc-relative load among them)
GUARDS = _guards(nam_ptr='4df804ed00288bb0', snap_ptr='10b5652804468ab0', lib_set='2de9f04f0c281646', app_malloc='70b50646', app_free='70b50446',
                 app_reply='70b5012a14460e46', midi_route='10b54288c2f30713', nam_store='2de9f04f82469846', snap_store='f0b565281e468bb0',
                 nam_empty='4df804ed00288bb0', snap_empty='4df804ed65288bb0', snap_name='70b5652814468ab0', nam_name='f0b5051e0f468bb0', state_lock='eff3108072b67047',
                 state_unlock='80f3108870470028')

GP150 = Target(
    model='GP-150', version='V1.1.1', app_version='V111', vfx_on_device=True,
    lib_init=0x3f4c, lib_init_call=0x26d9c, l_ptr=0x20258514, nam_ptr=0xe4cc, snap_ptr=0xeef4, nam_name=0xe85c,
    midi_route=0x82fc, midi_table=0x30ad0, app_malloc=0x6ac, app_free=0x70a, app_reply=0x1adcc,
    nam_store=0xea78, snap_store=0xf55c, nam_empty=0xe7f4, snap_empty=0xf104, snap_name=0xf16c, state_lock=0x664, state_unlock=0x66c,
    enter_update=0x1a248, delay_ms=0x2295c, periph_1d=0x2dbb0, periph_on=0x2daf4, periph_0d=0x2d964, periph_0c=0x2d8f4,
    periph_0e=0x2d92c, restart_base=0x2025cb34, restart_buf=0x2025a710,
    lib_count=0x40ec, lib_get=0x3f20, lib_load=0x410c, lib_find=0x4084, lib_set=0x997c, preset_load=0xae80,
    preset_state=0x2025bb34, preset=0x2025ab34, loaded_hdr=0x20266708,
    rt_entry=0x460, lcd_send=0x2fe40, ticks=0x202584e0, screen=0x202584f4,
    flash_read=0x10b5c, flash_erase=0x10978, flash_program=0x10a98, boot_check=0x20e38, audio_wait=0x5d28,
    key_scan=0x151d4, ui_post=0x2a760, lv_flush_wait=0x80030584, lv_tick_inc=0x8002f6e8, lv_tick=0x20258fe4,
    key_bits=(0, 1, 2, 3, 4, 5, 8, 9, 10, 11, 12), itcm_end=0x353e9, guards=GUARDS)

GP180 = Target(
    model='GP-180', version='V1.1.1', app_version='V111', vfx_on_device=True,     # VFX proven on the GP-180 itself (confirmed by the owner)
    lib_init=0x3eb4, lib_init_call=0x271f2, l_ptr=0x20258520, nam_ptr=0xe628, snap_ptr=0xf050, nam_name=0xe9b8,
    midi_route=0x8228, midi_table=0x31224, app_malloc=0x6a8, app_free=0x706, app_reply=0x1b124,
    nam_store=0xebd4, snap_store=0xf6b8, nam_empty=0xe950, snap_empty=0xf260, snap_name=0xf2c8, state_lock=0x660, state_unlock=0x668,
    enter_update=0x1a4dc, delay_ms=0x22db0, periph_1d=0x2e300, periph_on=0x2e244, periph_0d=0x2e0a0, periph_0c=0x2e030,
    periph_0e=0x2e068, restart_base=0x2025cb8c, restart_buf=0x2025a768,
    lib_count=0x4054, lib_get=0x3e88, lib_load=0x4074, lib_find=0x3fec, lib_set=0x9894, preset_load=0xae84,
    preset_state=0x2025bb8c, preset=0x2025ab8c, loaded_hdr=0x20266760,
    rt_entry=0x45c, lcd_send=0x30590, ticks=0x202584ec, screen=0x20258500,
    flash_read=0x10cb8, flash_erase=0x10ad4, flash_program=0x10bf4, boot_check=0x2128c, audio_wait=0x5c54,
    key_scan=0x15330, ui_post=0x2ae08, lv_flush_wait=0x800343b8, lv_tick_inc=0x8003351c, lv_tick=0x20259030,
    # ~(raw | 0xfcf00000) at 0x232ce: more keys than the GP-150; which bit is which button is not mapped
    key_bits=tuple(range(20)) + (24, 25), itcm_end=0x35bf9, guards=GUARDS)

RESTART_OFF = 0x26
RESTART_BUF_SIZE = 0x424

TARGETS = {(t.model, t.version): t for t in (GP150, GP180)}


def of(model, version='V1.1.1'):
    try:
        return TARGETS[model, version]
    except KeyError:
        raise ValueError('the app addresses of %s %s are not mapped (core/targets.py has %s)' % (
            model, version, ', '.join('%s %s' % k for k in TARGETS))) from None


def for_project(project):
    """the table of an opened image; refuses a model, firmware version or app label it was not made for"""
    t = of(project.model, project.fw.version)
    if project.app.version != t.app_version:
        raise ValueError('the app of this image is %s; core/targets.py maps %s for the %s' % (project.app.version, t.app_version, t.model))
    return t
