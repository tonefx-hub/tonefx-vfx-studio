"""The window of its own: what surrounds the studio, and that the server lives and dies with it."""
import socket
import urllib.request

import pytest
from fastapi import FastAPI

from tonefx_studio import window
from tonefx_studio.__main__ import main


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_library_comes_from_the_package_and_is_never_downloaded(monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("tried to download"))
    window._webui()
    from webui import webui_bindings
    assert webui_bindings.lib is not None


def test_the_page_loads_the_studio_and_reports_the_window():
    page = window.page("http://localhost:8160/")
    assert 'src="http://localhost:8160/"' in page and "webui.js" in page and "microphone" in page


@pytest.mark.parametrize("opens", [True, False])
def test_the_server_stops_with_the_window(monkeypatch, opens):
    port, seen = free_port(), []
    stub = FastAPI()                                # the real app starts only once per process (its MCP session manager)
    stub.get("/api/health")(lambda: {"workspace": "x"})
    monkeypatch.setattr(window, "APP", stub)
    url = "http://localhost:%d" % port

    def show(address):
        seen.append(urllib.request.urlopen(address + "api/health").status)
        assert window.running(url)
        if not opens:
            monkeypatch.setattr(window.webbrowser, "open", lambda u: (_ for _ in ()).throw(KeyboardInterrupt))
        return opens

    monkeypatch.setattr(window, "show", show)
    assert window.run("127.0.0.1", port, url) == 0
    assert seen == [200] and not window.running(url)


def test_a_second_launch_only_opens_a_window(monkeypatch):
    import uvicorn
    monkeypatch.setattr(window, "running", lambda url: True)
    monkeypatch.setattr(uvicorn, "Server", lambda *a: pytest.fail("started another server"))
    monkeypatch.setattr(window, "show", lambda url: True)
    assert window.run("127.0.0.1", 8160, "http://localhost:8160") == 0


def test_window_is_refused_with_lan():
    with pytest.raises(SystemExit):
        main(["--window", "--lan", "--no-sdk-update"])
