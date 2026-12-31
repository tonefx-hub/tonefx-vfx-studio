"""The marketplace sign-in, through the SDK (`vfx-sdk login`): the studio starts it, shows the address to open, and
asks the SDK whether it is done. Publishing uses the same sign-in, so the studio never sees a password or a token."""
import asyncio
import re
import sys

from . import sdk

URL = re.compile(r"https?://\S+#/cli-login\S*")


class Login:
    def __init__(self):
        self.url: str | None = None
        self.state = "idle"           # idle | waiting | done | failed
        self.error: str | None = None
        self.proc = None

    def as_dict(self) -> dict:
        return {"state": self.state, "url": self.url, "error": self.error}


LOGIN = Login()


async def start() -> dict:
    if LOGIN.state == "waiting":
        return LOGIN.as_dict()
    LOGIN.url, LOGIN.error, LOGIN.state = None, None, "waiting"
    LOGIN.proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "tonefx_vfx", "login", "--no-browser", "--json",
        cwd=str(sdk.WORKSPACE), env=sdk._env(), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    asyncio.create_task(_watch(LOGIN.proc))
    for _ in range(100):                 # the address is printed in the first second or so
        if LOGIN.url or LOGIN.state != "waiting":
            break
        await asyncio.sleep(0.05)
    return LOGIN.as_dict()


async def _watch(proc):
    async def read_err():
        async for raw in proc.stderr:
            m = URL.search(raw.decode("utf-8", "replace"))
            if m and not LOGIN.url:
                LOGIN.url = m.group(0)
    reader = asyncio.create_task(read_err())
    out = await proc.stdout.read()
    await reader
    code = await proc.wait()
    if code == 0:
        LOGIN.state = "done"
    else:
        LOGIN.state = "failed"
        LOGIN.error = (out.decode("utf-8", "replace").strip() or "the sign-in did not finish")[:500]


async def cancel() -> dict:
    if LOGIN.proc and LOGIN.state == "waiting":
        LOGIN.proc.terminate()
        LOGIN.state, LOGIN.error = "failed", "cancelled"
    return LOGIN.as_dict()


async def session() -> dict:
    """who is signed in on this computer, and whether that account may publish"""
    try:
        data = await sdk.run(["whoami"], timeout=60)
    except sdk.SdkFailed:
        return {"signed_in": False}
    if not data.get("ok"):
        return {"signed_in": False}
    return {"signed_in": True, "name": data.get("name"), "canPublish": bool(data.get("canPublish")),
            "canVerified": bool(data.get("canVerified")), "emailConfirmed": bool(data.get("emailConfirmed")),
            "fwDev": bool(data.get("fwDev"))}


async def logout() -> dict:
    data = await sdk.run(["logout"], timeout=60)
    if not data.get("ok"):
        raise sdk.SdkFailed(sdk.failed(data))
    return {"removed": bool(data.get("removed"))}
