"""The bridge to the ToneFX VFX Effects SDK. Every action of the studio is one `vfx-sdk <command> --json` run in the
workspace, so the SDK stays the only place that knows how to build, test, preview, install and publish."""
import asyncio
import json
import os
import sys
from pathlib import Path

from .config import WORKSPACE


class SdkFailed(Exception):
    """the SDK refused or could not do it: the message is for the person"""

    def __init__(self, message, data=None):
        super().__init__(message)
        self.message, self.data = message, data


def _env():
    env = dict(os.environ)
    here = Path(sys.executable).parent
    # the venv's own scripts first, so an agent running `vfx-sdk` gets this SDK (Windows keeps them in Scripts/)
    env["PATH"] = os.pathsep.join([str(here), str(here / "Scripts"), env.get("PATH", "")])
    env["PYTHONUTF8"] = "1"                     # the JSON is read as UTF-8; a pipe on Windows defaults to the ANSI code page
    env.pop("PYTHONIOENCODING", None)
    return env


async def run(args, *, cwd=None, timeout=300, stdin=None, module="tonefx_vfx"):
    """-> the JSON the command printed (its 'ok' may be False). Raises SdkFailed when it prints nothing usable."""
    folder = Path(cwd or WORKSPACE)
    try:
        folder.mkdir(parents=True, exist_ok=True)           # the first action of a new studio creates its workspace folder
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", module, *args, "--json", cwd=str(folder), env=_env(),
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as e:
        raise SdkFailed("could not start the SDK: %s" % e)
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise SdkFailed("the SDK took more than %d s and was stopped" % timeout)
    try:
        return json.loads(out.decode("utf-8") or "{}")
    except ValueError:
        tail = (err or out).decode("utf-8", "replace").strip().splitlines()[-5:]
        raise SdkFailed("the SDK did not answer:\n" + "\n".join(tail))


def failed(data):
    """the message of a result that says ok: false"""
    return data.get("error") or "the SDK did not do it"
