import subprocess
import sys
import time

import pytest

from tonefx_studio import launcher, window


@pytest.fixture
def started(tmp_path, monkeypatch):
    """runs a small program in place of the studio; -> (calls, message boxes)"""
    calls, boxes, real, python = [], [], subprocess.Popen, sys.executable
    monkeypatch.setattr(launcher, "HOME", tmp_path)
    monkeypatch.setattr(launcher, "LOG", tmp_path / "studio.log")
    monkeypatch.setattr(launcher, "message", lambda text, error=False: boxes.append((text, error)))

    def call(args, **how):
        calls.append((args, how))
        return real([python, "-c", started_code[0]], **how)
    started_code = [""]
    monkeypatch.setattr(launcher.subprocess, "Popen", call)
    monkeypatch.setattr(launcher, "splash", lambda opening: None)
    return started_code, calls, boxes


def test_a_normal_end_says_nothing(started, tmp_path):
    code, calls, boxes = started
    code[0] = "print('olá')"
    assert launcher.main(["--port", "9000"]) == 0 and boxes == []
    args, how = calls[0]
    assert args[1:] == ["-m", "tonefx_studio", "--window", "--no-sdk-update", "--port", "9000"]
    assert how["env"][launcher.HIDDEN] == "1" and how["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert "olá" in (tmp_path / "studio.log").read_text(encoding="utf-8")


def test_a_failure_is_shown_with_what_this_start_printed(started, tmp_path):
    (tmp_path / "studio.log").write_text("de antes\n")
    code, _, boxes = started
    code[0] = "import sys; sys.exit('a porta está em uso')"
    assert launcher.main([]) == 1
    (text, error), = boxes
    assert error and "a porta está em uso" in text and "de antes" not in text


def test_pythonw_starts_the_python_beside_it(started, monkeypatch, tmp_path):
    _, calls, _ = started
    monkeypatch.setattr(launcher.sys, "executable", str(tmp_path / "pythonw.exe"))
    launcher.main([])
    assert calls[0][0][0] == str(tmp_path / "python.exe")


def test_without_a_console_the_browser_fallback_ends_with_a_box(monkeypatch):
    import types
    import uvicorn
    boxes = []

    class Server:
        started, should_exit = False, False

        def __init__(self, config):
            pass

        def run(self):
            import time
            self.started = True
            while not self.should_exit:
                time.sleep(0.01)
    monkeypatch.setenv(launcher.HIDDEN, "1")
    monkeypatch.setattr(uvicorn, "Server", Server)
    monkeypatch.setattr(window, "running", lambda url: False)
    monkeypatch.setattr(window, "show", lambda url: False)
    monkeypatch.setattr(window, "webbrowser", types.SimpleNamespace(open=lambda url: None))
    monkeypatch.setattr(launcher, "message", lambda text, error=False: boxes.append(text))
    assert window.run("127.0.0.1", 8160, "http://localhost:8160") == 0 and len(boxes) == 1


def test_the_splash_waits_for_the_window(started, monkeypatch):
    """the studio says when its window is open, in the file it was given"""
    code, _, _ = started
    code[0] = "import time; from tonefx_studio import launcher; launcher.ready(); time.sleep(20)"
    seen = []

    def splash(opening):
        assert opening()
        end = time.monotonic() + 15
        while opening() and time.monotonic() < end:
            time.sleep(0.05)
        seen.append(opening())
        procs[0].kill()
    procs, popen = [], launcher.subprocess.Popen
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: procs.append(popen(*a, **k)) or procs[0])
    monkeypatch.setattr(launcher, "splash", splash)
    launcher.main([])
    assert seen == [False]


def test_a_quick_start_has_no_splash(monkeypatch):
    monkeypatch.setitem(sys.modules, "tkinter", None)                  # importing it would fail
    left = [True, True]
    launcher.splash(lambda: bool(left) and left.pop())


def test_without_a_screen_the_studio_opens_anyway(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "tkinter", None)
    monkeypatch.setattr(launcher, "WAIT", 0)
    launcher.splash(lambda: True)
    assert "sem tela de abertura" in capsys.readouterr().err


def test_the_splash_image_is_in_the_package():
    data = launcher.SPLASH.read_bytes()
    assert data.startswith(b"\x89PNG") and len(data) < 1 << 20
