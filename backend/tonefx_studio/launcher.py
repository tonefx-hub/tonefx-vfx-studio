"""Opens the studio's window on Windows without a console window: `pythonw -m tonefx_studio.launcher`.

The studio runs in python.exe with a console that has no window. Without any console, each program it starts (the compiler,
Claude Code) would open one of its own. What the studio prints goes to studio.log, and a failure is shown in a message box."""
import os
import subprocess
import sys
from pathlib import Path

from .config import HOME

LOG = HOME / "studio.log"
MAX_LOG = 1 << 20
HIDDEN = "TONEFX_STUDIO_HIDDEN"          # set for the studio started here: there is no console to read or to press Ctrl+C in


def message(text: str, error: bool = False) -> None:
    """a message box; it waits for OK"""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "ToneFX VFX Studio", (0x10 if error else 0x40) | 0x10000)     # in front


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    HOME.mkdir(parents=True, exist_ok=True)
    try:
        if LOG.stat().st_size > MAX_LOG:
            LOG.unlink()
    except OSError:                                  # none yet, or another studio is writing to it
        pass
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    with open(LOG, "ab") as log:
        start = log.seek(0, os.SEEK_END)
        code = subprocess.call(
            [str(python), "-m", "tonefx_studio", "--window", "--no-sdk-update", *argv],
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            env={**os.environ, HIDDEN: "1", "PYTHONUTF8": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if code:
        with open(LOG, "rb") as log:
            log.seek(start)
            said = log.read().decode("utf-8", "replace").strip()
        message("O estúdio não abriu ou parou com erro.\n\n%s\n\nRegistro completo: %s" % (said[-800:], LOG), error=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
