"""Opens the studio's window on Windows without a console window: `pythonw -m tonefx_studio.launcher`.

The studio runs in python.exe with a console that has no window. Without any console, each program it starts (the compiler,
Claude Code) would open one of its own. What the studio prints goes to studio.log, and a failure is shown in a message box.
If the window takes more than a moment to open, a splash screen is shown until it does."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .config import HOME

LOG = HOME / "studio.log"
MAX_LOG = 1 << 20
HIDDEN = "TONEFX_STUDIO_HIDDEN"          # set for the studio started here: there is no console to read or to press Ctrl+C in
READY = "TONEFX_STUDIO_READY"            # the file the studio makes when its window is open
SPLASH = Path(__file__).with_name("splash.png")
WAIT, AT_LEAST, AT_MOST = 0.4, 1.0, 90.0  # seconds: before the splash, and how long it stays


def message(text: str, error: bool = False) -> None:
    """a message box; it waits for OK"""
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "ToneFX VFX Studio", (0x10 if error else 0x40) | 0x10000)     # in front


def ready() -> None:
    """called by the studio: its window is open, the splash can go"""
    path = os.environ.get(READY)
    if path:
        try:
            Path(path).touch()
        except OSError:                              # the splash leaves by itself after AT_MOST
            pass


def splash(opening) -> None:
    """the splash screen while opening() is true. It is only a courtesy: without Tk or a screen there is none"""
    begin = time.monotonic()
    while opening():
        if time.monotonic() - begin > WAIT:
            break
        time.sleep(0.05)
    else:
        return
    try:
        import tkinter
        root = tkinter.Tk()
    except Exception as error:
        print("sem tela de abertura: %s" % error, file=sys.stderr)
        return
    try:
        root.withdraw()
        root.title("ToneFX VFX Studio")
        root.overrideredirect(True)                  # no title bar
        image = tkinter.PhotoImage(master=root, file=str(SPLASH))
        w, h = image.width(), image.height()
        root.geometry("%dx%d+%d+%d" % (w, h, (root.winfo_screenwidth() - w) // 2, (root.winfo_screenheight() - h) // 2))
        canvas = tkinter.Canvas(root, width=w, height=h, highlightthickness=0, background="#0B0F17")
        canvas.pack()
        canvas.create_image(0, 0, image=image, anchor="nw")
        canvas.create_text(w - 16, h - 18, text="Opening the studio…", fill="#9CA3AF", anchor="e", font=("Segoe UI", 10))
        bar = canvas.create_rectangle(0, h - 3, 0, h, fill="#38BDF8", width=0)
        root.attributes("-topmost", True)
        root.deiconify()
        shown = time.monotonic()

        def tick():
            passed = time.monotonic() - shown
            if passed > AT_MOST or (passed > AT_LEAST and not opening()):
                root.quit()
                return
            x = (passed * 0.6 % 1.3 - 0.3) * w       # a short line that crosses the bottom edge
            canvas.coords(bar, x, h - 3, x + 0.3 * w, h)
            root.after(30, tick)
        tick()
        root.mainloop()
    except Exception as error:
        print("sem tela de abertura: %s" % error, file=sys.stderr)
    finally:
        root.destroy()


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
    with open(LOG, "ab") as log, tempfile.TemporaryDirectory(prefix="tonefx-", ignore_cleanup_errors=True) as folder:
        opened = Path(folder) / "ready"
        start = log.seek(0, os.SEEK_END)
        studio = subprocess.Popen(
            [str(python), "-m", "tonefx_studio", "--window", "--no-sdk-update", *argv],
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            env={**os.environ, HIDDEN: "1", READY: str(opened), "PYTHONUTF8": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        splash(lambda: studio.poll() is None and not opened.exists())
        code = studio.wait()
    if code:
        with open(LOG, "rb") as log:
            log.seek(start)
            said = log.read().decode("utf-8", "replace").strip()
        message("O estúdio não abriu ou parou com erro.\n\n%s\n\nRegistro completo: %s" % (said[-800:], LOG), error=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
