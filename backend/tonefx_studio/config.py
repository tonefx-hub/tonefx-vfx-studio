"""Where the studio keeps its files, and what it listens on. Everything can be moved with an environment variable."""
import os
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
# the checkout (extras/ and frontend/ live beside backend/); an installed package has no checkout: set TONEFX_STUDIO_ROOT
ROOT = Path(os.environ.get("TONEFX_STUDIO_ROOT") or PACKAGE.parents[1])


def _home() -> Path:
    if os.environ.get("TONEFX_STUDIO_HOME"):
        return Path(os.environ["TONEFX_STUDIO_HOME"])
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "tonefx-vfx-studio"


HOME = _home()
WORKSPACE = Path(os.environ.get("TONEFX_STUDIO_WORKSPACE") or HOME / "workspace")   # a vfx-sdk workspace: effects/<name>/
AI_CONFIG = HOME / "ai-config"          # the AI's own Claude Code config: never the user's ~/.claude
EXTRAS = Path(os.environ.get("TONEFX_STUDIO_EXTRAS") or ROOT / "extras")
FRONTEND = Path(os.environ.get("TONEFX_STUDIO_FRONTEND") or ROOT / "frontend" / "dist")
HOST = os.environ.get("TONEFX_STUDIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("TONEFX_STUDIO_PORT", "8160"))
