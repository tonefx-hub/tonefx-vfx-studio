"""The studio in a window of its own (`tonefx-studio --window`): WebUI opens an installed Chrome, Edge or Chromium without tabs
or address bar, with a profile kept only for the studio. Closing the window stops the studio."""
import html
import json
import os
import platform
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from . import launcher
from .config import HOME

TITLE = "ToneFX VFX Studio"
SIZE = (1280, 800)
APP = "tonefx_studio.app:app"
# the page is another origin (port) than WebUI's own: what the studio uses has to be allowed by name
ALLOW = "microphone; clipboard-read; clipboard-write; autoplay; fullscreen"


def _webui():
    """the library, only from the binaries in its package. By itself, 2.5.8 looks for a Linux build that the package does not
    bring and downloads an unpinned nightly in its place"""
    from webui import load_library
    if sys.platform == "linux":
        arch = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())
        load_library._get_library_folder_name = lambda: "/webui-linux-gcc-%s/libwebui-2.so" % arch
    load_library._download_library = lambda: None
    from webui import webui
    return webui


def page(url: str) -> str:
    """WebUI's page around the studio: its script is what tells that the window was closed"""
    return ('<!doctype html><html><head><meta charset="utf-8"><title>%s</title><link rel="icon" href="%sicon.svg">'
            '<script src="webui.js"></script></head><body style="margin:0;overflow:hidden;background:#111">'
            '<iframe src="%s" allow="%s" style="border:0;display:block;width:100vw;height:100vh"></iframe></body></html>'
            % (TITLE, html.escape(url), html.escape(url), ALLOW))


def show(url: str) -> bool:
    """open the window and wait until it is closed. False: it could not be opened"""
    try:
        webui = _webui()
        window = webui.Window()
        profile = HOME / "window"
        profile.mkdir(parents=True, exist_ok=True)
        window.set_profile("ToneFX", str(profile))
        window.set_size(*SIZE)
        window.set_center()
        with socket.socket() as s:                  # WebUI's own choice may repeat between two studios opened together
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        window.set_port(port)
        if not window.show_browser(page(url), webui.Browser.ChromiumBased):
            return False
        launcher.ready()
    except Exception as error:                      # no library for this system, no browser: the caller has another way
        print("janela própria indisponível: %s" % error, file=sys.stderr)
        return False
    try:
        while webui.wait_async():                   # not wait(): it would hold Ctrl+C until the window closes
            time.sleep(0.1)
    except KeyboardInterrupt:
        window.close()
    return True


def running(url: str) -> bool:
    """a studio already answers there"""
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=2) as r:
            return "workspace" in json.load(r)
    except (OSError, ValueError):
        return False


def run(host: str, port: int, url: str) -> int:
    """serve the studio while its window is open. If it is already running, only open another window to it"""
    import uvicorn
    server = thread = None
    if not running(url):
        server = uvicorn.Server(uvicorn.Config(APP, host=host, port=port, log_level="info",
                                               timeout_graceful_shutdown=3))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            if not thread.is_alive():
                print("O estúdio não iniciou: a porta %d pode estar em uso (use --port)." % port, file=sys.stderr)
                return 1
            time.sleep(0.05)
    try:
        if not show(url + "/"):
            print("Abrindo no navegador. Ctrl+C encerra o estúdio.", flush=True)
            webbrowser.open(url)
            launcher.ready()
            if thread and os.environ.get(launcher.HIDDEN):            # no console to end it from
                launcher.message("O estúdio está aberto no navegador.\n\nClique em OK quando quiser encerrar o estúdio.")
                return 0
            while thread and thread.is_alive():
                thread.join(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.should_exit = True
            thread.join(10)
    return 0
