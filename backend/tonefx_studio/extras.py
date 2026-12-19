"""Optional parts of the studio: each folder under extras/ with an extra.py that has `register(app)` and `INFO`.

Nothing in the core imports an extra. Removing a folder removes its menu entry and its routes, and nothing else changes.
"""
import importlib.util
import logging
import sys
from pathlib import Path

from .config import EXTRAS

log = logging.getLogger("tonefx_studio.extras")
LOADED: list[dict] = []


def load_extras(app, root=None) -> list[dict]:
    """registers every extra found in `root` (default: the checkout's extras/) -> what was loaded"""
    LOADED.clear()
    root = Path(root or EXTRAS)
    if not root.is_dir():
        return LOADED
    for folder in sorted(root.iterdir()):
        path = folder / "extra.py"
        if not path.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location("tonefx_extra_" + folder.name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
            module.register(app)
            LOADED.append(dict(module.INFO, id=folder.name))
        except Exception:                                # a broken extra must not take the studio down
            log.exception("extra %s not loaded", folder.name)
    return LOADED

