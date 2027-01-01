"""What differs on Windows: line endings, the code page of pipes, the drive in a path and the claude.cmd that npm installs.
The checks that do not need Windows run everywhere."""
import asyncio
import json
import sys
import time

import pytest

from tonefx_studio import ai, app, projects, sdk

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
MANIFEST = {"manifest": 2, "id": "0x7F000001", "sources": ["effect.c"], "targets": {}}


@pytest.fixture
def effect(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "WORKSPACE", tmp_path)
    folder = tmp_path / "effects" / "fx"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (folder / "effect.c").write_bytes(b"int a;\n")
    return folder


def test_saving_does_not_change_line_endings(effect):
    assert projects.save("fx", source="int a;\r\nint b;\r\n")["source"] == "int a;\nint b;\n"
    assert (effect / "effect.c").read_bytes() == b"int a;\r\nint b;\r\n"
    projects.save("fx", source="int a;\nint b;\n")
    assert (effect / "effect.c").read_bytes() == b"int a;\nint b;\n"
    assert b"\r" not in (effect / "manifest.json").read_bytes()


@pytest.mark.parametrize("path", ["/home/a/effects/fx/effect.c", "C:\\Users\\Ana Silva\\effects\\fx\\effect.c", "effect.c"])
def test_compiler_errors_name_the_file_of_the_editor(path):
    found = projects._diagnostics(["fx: compile failed:\n%s:72:9: error: expected expression" % path])
    assert found == [{"file": "effect.c", "line": 72, "col": 9, "severity": "error", "message": "expected expression"}]


def test_sdk_answer_keeps_its_accents(tmp_path, monkeypatch):
    (tmp_path / "answers.py").write_text(
        "import json\nprint(json.dumps({'ok': False, 'error': 'permiss\\u00e3o \\u2192'}, ensure_ascii=False))\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    assert asyncio.run(sdk.run([], cwd=tmp_path, module="answers"))["error"] == "permiss\u00e3o \u2192"


def test_scripts_are_served_as_javascript():
    assert app.mimetypes.guess_type("index.js")[0] == "text/javascript"


@pytest.fixture
def shim(effect, tmp_path, monkeypatch):
    """a claude.cmd like the one npm installs, running a script in place of the CLI"""
    folder = tmp_path / "npm"
    folder.mkdir()
    (folder / "claude.cmd").write_text('@echo off\n"%s" "%%~dp0cli.py" %%*\n' % sys.executable)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(ai, "WORKSPACE", tmp_path)
    monkeypatch.setattr(ai, "AI_CONFIG", tmp_path / "config")
    return folder / "cli.py"


@on_windows
def test_assistant_runs_through_the_npm_shim(shim):
    shim.write_text(
        "import json, sys\n"
        "said = json.dumps([sys.argv[1:], sys.stdin.buffer.read().decode('utf-8')])\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': said}]}}))\n", encoding="utf-8")
    prompt = 'um drive 100% "quente" & macio\ncom acentua\u00e7\u00e3o'

    async def check():
        run = ai.Run("r1", "fx", prompt, False)
        await ai.Assistant()._execute(run)
        return run

    run = asyncio.run(check())
    assert run.status == "done", run.message
    args, given = json.loads(run.said[0])
    assert args[0] == "-p" and {"Bash(vfx-sdk *)", "PowerShell(vfx-sdk *)"} <= set(args)
    assert given.endswith(prompt)


def test_finds_the_cli_of_the_native_installer_out_of_path(tmp_path, monkeypatch):
    monkeypatch.setattr(ai.sys, "platform", "win32")
    monkeypatch.setattr(ai.shutil, "which", lambda name: None)
    monkeypatch.setattr(ai.Path, "home", lambda: tmp_path)
    assert not ai.Assistant().available()
    exe = tmp_path / ".local" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    assert ai.Assistant().available() and ai.claude_command() == str(exe)


@on_windows
def test_cancel_ends_the_cli_behind_the_shim(shim, tmp_path):
    beat = tmp_path / "beat"
    shim.write_text(
        "import pathlib, time\n"
        "for n in range(600):\n"
        "    pathlib.Path(%r).write_text(str(n))\n"
        "    time.sleep(0.05)\n" % str(beat), encoding="utf-8")

    async def check():
        assistant = ai.Assistant()
        run = assistant.current = ai.Run("r1", "fx", "x", False)
        task = asyncio.create_task(assistant._execute(run))
        for _ in range(200):
            if beat.exists():
                break
            await asyncio.sleep(0.05)
        assert beat.exists()
        assert await assistant.cancel("fx")
        await asyncio.wait_for(task, 10)
        return run

    assert asyncio.run(check()).status == "cancelled"
    time.sleep(0.3)
    last = beat.read_text()
    time.sleep(0.5)
    assert beat.read_text() == last
