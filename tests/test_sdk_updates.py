import subprocess
import sys
import urllib.error

import pytest

from tonefx_studio import sdk_updates

OLD, LATEST = "a" * 40, "b" * 40


def test_current_sdk_does_not_run_installer(monkeypatch, capsys):
    monkeypatch.setattr(sdk_updates, "installed_revision", lambda: (True, LATEST))
    monkeypatch.setattr(sdk_updates, "latest_revision", lambda: LATEST)
    monkeypatch.setattr(sdk_updates.subprocess, "run", lambda *args, **kwargs: pytest.fail("an up-to-date SDK must not be reinstalled"))
    sdk_updates.ensure_latest()
    assert "SDK atualizado (bbbbbbb)" in capsys.readouterr().out


def test_updates_before_using_new_revision(monkeypatch, capsys):
    revisions = iter([(True, OLD), (True, LATEST)])
    monkeypatch.setattr(sdk_updates, "installed_revision", lambda: next(revisions))
    monkeypatch.setattr(sdk_updates, "latest_revision", lambda: LATEST)
    monkeypatch.setattr(sdk_updates.importlib.util, "find_spec", lambda name: object())
    calls = []
    monkeypatch.setattr(sdk_updates.subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    sdk_updates.ensure_latest()
    command, options = calls[0]
    assert command[:3] == [sys.executable, "-m", "pip"]
    assert "--upgrade" in command and command[-1].endswith("@main")
    assert options["check"] and options["timeout"] == 300
    assert "SDK atualizado (bbbbbbb)" in capsys.readouterr().out


def test_uv_targets_same_python_when_pip_is_missing(monkeypatch):
    monkeypatch.setattr(sdk_updates.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(sdk_updates.shutil, "which", lambda name: "/bin/uv")
    command = sdk_updates.installer_command()
    assert command[:5] == ["/bin/uv", "pip", "install", "--python", sys.executable]
    assert command[5:7] == ["--upgrade-package", "tonefx-vfx-sdk"]


def test_offline_start_keeps_installed_sdk(monkeypatch, capsys):
    monkeypatch.setattr(sdk_updates, "installed_revision", lambda: (True, OLD))
    def offline():
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(sdk_updates, "latest_revision", offline)
    sdk_updates.ensure_latest()
    assert "usando o SDK instalado" in capsys.readouterr().out
    monkeypatch.setattr(sdk_updates, "installed_revision", lambda: (False, None))
    with pytest.raises(RuntimeError, match="ainda não está instalado"):
        sdk_updates.ensure_latest()


def test_failed_update_keeps_installed_sdk(monkeypatch, capsys):
    monkeypatch.setattr(sdk_updates, "installed_revision", lambda: (True, OLD))
    monkeypatch.setattr(sdk_updates, "latest_revision", lambda: LATEST)
    monkeypatch.setattr(sdk_updates, "installer_command", lambda: ["test-installer"])
    def failed(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "test-installer")
    monkeypatch.setattr(sdk_updates.subprocess, "run", failed)
    sdk_updates.ensure_latest()
    assert "continuando com a versão instalada" in capsys.readouterr().out


def test_cli_checks_updates_unless_disabled(monkeypatch):
    from tonefx_studio.__main__ import main
    import uvicorn
    monkeypatch.delenv("TONEFX_STUDIO_AUTO_UPDATE_SDK", raising=False)
    calls = []
    monkeypatch.setattr(sdk_updates, "ensure_latest", lambda: calls.append("update"))
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: calls.append("server"))
    main(["--no-open"])
    assert calls == ["update", "server"]
    calls.clear()
    main(["--no-open", "--no-sdk-update"])
    assert calls == ["server"]
    calls.clear()
    monkeypatch.setenv("TONEFX_STUDIO_AUTO_UPDATE_SDK", "0")
    main(["--no-open"])
    assert calls == ["server"]
