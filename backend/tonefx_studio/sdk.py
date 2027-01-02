"""The bridge to the ToneFX VFX Effects SDK. Every action of the studio is one `vfx-sdk <command> --json` run in the
workspace, so the SDK stays the only place that knows how to build, test, preview, install and publish."""
import asyncio
import json
import os
import sys
from pathlib import Path

from .config import WORKSPACE

# what every AI that writes an effect is told: the built-in assistant (ai.py) and the agents connected through MCP (mcp.py)
RATE_RULE = """Sample rate: the same source must work at 44100 Hz and 48000 Hz, because the pedals differ. Keep the rate init() receives in the
state (s->rate = env->rate) and always compute with VFX_RATE(s->rate): in a pedal's build it is a constant, so the compiler solves
what depends only on it. Everything that depends on time or frequency (filter coefficients, envelopes, LFO increments, delay
lengths, smoothing) must follow it, so the effect sounds the same at both rates. Never write 44100 or 48000 as the running rate,
and do not use VFX_RATE_HZ itself. Size buffers for VFX_MAX_RATE, and leave .rates at 0 (any rate).
The pedals have little processing power. What depends only on the rate: compute it in process(), before the sample loop, as a local
const. What also depends on a knob: keep it in the state and compute it again only when the knob changes. In the sample loop: no
division, vfx_exp2f, vfx_sin01 or vfx_log2f that can be done outside it."""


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
