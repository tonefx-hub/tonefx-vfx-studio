"""`tonefx-studio`: the studio on http://127.0.0.1:8160 (or --port / --host). It opens the page unless --no-open."""
import argparse
import os
import sys
import webbrowser

from . import __version__


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tonefx-studio", description="ToneFX VFX Studio: write, build, hear and publish effects")
    ap.add_argument("--host", default=os.environ.get("TONEFX_STUDIO_HOST", "127.0.0.1"), help="default 127.0.0.1: the studio has no login, keep it on this computer")
    ap.add_argument("--port", type=int, default=int(os.environ.get("TONEFX_STUDIO_PORT", "8160")))
    ap.add_argument("--workspace", help="the folder of effects (default: the studio's own, see config.py)")
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    ap.add_argument("--window", action="store_true", help="open in a window of its own; closing it stops the studio")
    ap.add_argument("--no-sdk-update", action="store_true", default=os.environ.get("TONEFX_STUDIO_AUTO_UPDATE_SDK") == "0",
                    help="use the installed SDK without checking for updates")
    ap.add_argument("--lan", action="store_true",
                    help="also serve the local network (phone, tablet), with a token printed at start. Anyone with the link "
                         "can use your marketplace account and AI: share it only with yourself")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if a.window and (a.lan or a.no_open):
        ap.error("--window does not go with --lan or --no-open")
    if not a.no_sdk_update:
        from .sdk_updates import ensure_latest
        try:
            ensure_latest()
        except RuntimeError as error:
            print(str(error), file=sys.stderr)
            return 1
    import secrets
    import socket
    if a.workspace:                                  # before config is imported: it reads the environment once
        os.environ["TONEFX_STUDIO_WORKSPACE"] = os.path.abspath(a.workspace)
    os.environ["TONEFX_STUDIO_HOST"] = "0.0.0.0" if a.lan else a.host
    os.environ["TONEFX_STUDIO_PORT"] = str(a.port)
    from .config import WORKSPACE
    import uvicorn
    url = "http://%s:%d" % ("localhost" if a.host in ("127.0.0.1", "0.0.0.0") else a.host, a.port)
    if a.lan:
        a.host = "0.0.0.0"
        os.environ["TONEFX_STUDIO_LAN_TOKEN"] = secrets.token_urlsafe(18)
        try:                                          # the address the network sees: no packet is sent
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.168.255.255", 1))
                ip = s.getsockname()[0]
        except OSError:
            ip = "<ip-deste-computador>"
        url = "http://%s:%d/?k=%s" % (ip, a.port, os.environ["TONEFX_STUDIO_LAN_TOKEN"])
        print("ToneFX VFX Studio %s (rede local) — workspace: %s\nno celular, abra:\n  %s\n"
              "a chave muda a cada início; não a compartilhe com ninguém." % (__version__, WORKSPACE, url), flush=True)
    else:
        print("ToneFX VFX Studio %s — workspace: %s\nopen %s  (Ctrl+C stops it)" % (__version__, WORKSPACE, url), flush=True)
    if a.window:
        from .window import run
        return run(a.host, a.port, url)
    if not a.no_open and not a.lan:
        webbrowser.open(url)
    uvicorn.run("tonefx_studio.app:app", host=a.host, port=a.port, log_level="info", timeout_graceful_shutdown=3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
