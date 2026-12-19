"""VFX: native effects shipped in NAM / SnapTone slots that join the effect lists of the blocks at boot (docs/vfx.md).

  listext.c     the boot hook on lib_init (XIP): copies each installed effect to SDRAM and adds it to its block's list; commands 0x1000..0x1003
  listext.py    the build: installs the hook ("vfx-slots" recipe op), the container and the .vfx (python -m fw_vfx.listext)
                (a .vfx is sent with tools/upload.py of the specification repository)
  emu.py        NAM slots for the UI emulator
  locate.py     finds in another model's app the addresses VFX uses (they are kept in core/targets.py)
  guests/       manifests (the same ones build the effect into the firmware)
  examples/     vfx-slots.json
  tests/        test_vfx_slots.py, probe_area.py (emulator), test_pedal_vfx_slots.py (pedal)
  docs/         vfx.md (current), gp180.md (the GP-180 map and state), vfx-historico.md (v1 to v4, removed from the code)

The public specification, guide, lessons learned and kit (packer, upload, SDK, examples) live in their own repository, the official
source: https://github.com/ricardojlrufino/vfx-guitar-plugin-spec
"""
