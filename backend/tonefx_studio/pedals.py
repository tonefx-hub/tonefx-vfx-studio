"""The pedals the SDK builds for and the slots (blocks) each one has. The data is the SDK's own: each target's
target.json, read from the installed package. Nothing here is typed by hand, so a new target in the SDK shows up here."""
import json
from functools import lru_cache
from importlib.resources import files

# the target.json key of a block -> the C enum vfx_block (the kind of block an effect declares with `.block = VFX_*`)
BLOCK_ENUM = {"gate": "GATE", "pre": "PRE", "wah": "WAH", "drive": "DRIVE", "amp": "AMP",
              "eq": "EQ", "mod": "MOD", "delay": "DELAY", "reverb": "REVERB"}

# the pedals `vfx-sdk install` writes to, and the ones of them without a restart command (tonefx_vfx/cli.py)
INSTALL, NO_RESTART = ("gp150", "pocketmaster", "gp50"), ("pocketmaster", "gp50")


@lru_cache(maxsize=1)
def targets() -> dict:
    root = files("tonefx_vfx") / "targets"
    out = {}
    for d in sorted(root.iterdir(), key=lambda p: p.name):
        meta = d / "target.json"
        if d.name.startswith("_") or not meta.is_file():
            continue
        t = json.loads(meta.read_text(encoding="utf-8"))
        blocks = []
        for key, b in (t.get("blocks") or {}).items():
            if key not in BLOCK_ENUM:
                continue
            blocks.append({"key": key, "menu": b.get("menu", key.upper()), "block": BLOCK_ENUM[key],
                           "memory": b.get("memory") or {},
                           "code": int(((b.get("link") or {}).get("code") or [0, 0])[1] or 0)})
        blocks.sort(key=lambda b: b["menu"])
        models = [f.get("model", "") for f in t.get("firmware", [])]
        cpu = next((flag.split("=", 1)[1].split("+", 1)[0]
                    for flag in (t.get("cpu") or {}).get("flags", []) if flag.startswith("-mcpu=")), None)
        out[t["id"]] = {
            "id": t["id"],
            "title": " / ".join(m for m in models if m) or t["id"],
            "models": models,
            "cpu": cpu,
            "rate": (t.get("audio") or {}).get("rate"),
            "midi": (t.get("midi") or {}).get("port"),
            "max_knobs": (t.get("params") or {}).get("max"),
            "max_bytes": (t.get("container") or {}).get("max_bytes"),
            "blocks": blocks,
            "install": t["id"] in INSTALL,
            "restart": t["id"] in INSTALL and t["id"] not in NO_RESTART,
        }
    return out


def get(pedal_id: str) -> dict | None:
    return targets().get(pedal_id)
