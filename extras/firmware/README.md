# Extra: firmware da GP-150

Optional. Delete this folder and the studio keeps working without the menu entry **Extras › Firmware**.

- `extra.py`: the routes (`/api/extras/firmware`) and the menu entry (`INFO`).
- `gp150/`: the GP-150 device code of fx-studio (`core/`, `fw_vfx/`, `sdk/`), copied as it is. It is only imported from here.

Status: inspect and upload work; flashing needs the golden reference files of the frame generator (environment variables
`GP150_FLASH_CAPTURE` and `GP150_FLASH_REF_BIN`); generating a firmware with the SDK's effects is not ready yet.
