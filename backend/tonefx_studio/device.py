"""Try an effect on the connected pedal: what its slots hold, and the write to one of them. The transfer is the SDK's
(`vfx-sdk install`); here are only the questions the screen has to ask and the messages for the person."""
import asyncio
import re

from . import pedals, sdk

ONE_SLOT = {"gp50": 1}              # the SDK writes only to this slot, and only while it is empty (targets/gp50/upload.py)
ROW = re.compile(r"^\s*(\d+)\s+(\d+) bytes\s+(?:\(empty\)|(\w+) (0x[0-9A-Fa-f]{8}) (.*?)(?: \[part (\d+) of (\d+)\])?)\s*$")
SHORT_ROW = re.compile(r"^(\d+): (.*)$")                                                # the GP-50's list
HELD = re.compile(r'slot (\d+) holds "([^"]*)"')
_port = asyncio.Lock()              # one conversation with the pedal at a time


class DeviceError(Exception):
    pass


class Occupied(DeviceError):
    """nothing was written: these slots hold something else, and the person has not agreed to replace it"""

    def __init__(self, held):
        super().__init__("Nada foi gravado. Já há outro efeito aqui: %s." % ", ".join("slot %d (%s)" % (n, name) for n, name in held))
        self.slots = [n for n, _ in held]


def parse_slots(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        m = ROW.match(line)
        if m:
            out.append({"slot": int(m[1]), "max_bytes": int(m[2]), "empty": m[4] is None, "block": m[3], "id": m[4],
                        "name": m[5], "part": int(m[6]) if m[6] else None})
            continue
        m = SHORT_ROW.match(line)
        if m:
            empty = m[2] == "empty"
            out.append({"slot": int(m[1]), "max_bytes": None, "empty": empty, "block": None, "id": None,
                        "name": None if empty else m[2], "part": None})
    return out


def explain(text: str, title: str) -> str:
    """the SDK's error, in the words of the screen"""
    if "no MIDI port matching" in text:
        return "Não encontrei o pedal (%s). Ligue-o, conecte o cabo USB e tente de novo." % title
    if "is another program using" in text:
        return "Outro programa está usando o pedal. Feche o aplicativo do pedal (ou a página que o usa) e tente de novo."
    if "did not acknowledge" in text or "no reply to command" in text or "sending timed out" in text:
        return "O pedal não respondeu. Ele precisa estar com um firmware que aceita efeitos VFX. Se já está, desligue e ligue o pedal."
    lines = [s for s in text.strip().splitlines() if s.strip()]
    return (lines[-1] if lines else "o pedal não respondeu").removeprefix("error: ")


def _pedal(target: str) -> dict:
    pedal = pedals.get(target)
    if pedal is None or not pedal["install"]:
        raise DeviceError("O Studio ainda não grava efeitos neste pedal.")
    return pedal


async def _install(pedal: dict, args: list[str]) -> dict:
    """one `vfx-sdk install`. A target can serve more than one model (GP-150, GP-180), each with its own port name"""
    data = {}
    for port in dict.fromkeys([pedal["midi"], *pedal["models"]]):
        if not port:
            continue
        data = await sdk.run(["install", *args, "--target", pedal["id"], "--port", port], timeout=300)
        if "no MIDI port matching" not in _said(data):
            break
    return data


def _said(data: dict) -> str:
    return str(data.get("output") or data.get("error") or "")


async def slots(target: str) -> list[dict]:
    pedal = _pedal(target)
    async with _port:
        data = await _install(pedal, ["--list"])
    if not data.get("ok"):
        raise DeviceError(explain(_said(data), pedal["title"]))
    found = parse_slots(_said(data))
    only = ONE_SLOT.get(target)
    return [s for s in found if only is None or s["slot"] == only]


async def install(pid: str, target: str, slot: int, *, replace: list[int], restart: bool) -> dict:
    """write the last build. `replace`: the occupied slots the person agreed to lose. The first try never overwrites: the
    pedal itself says what is in the way, also for an effect that takes several slots."""
    pedal = _pedal(target)
    args = [pid, "--slot", str(slot), "--yes"]
    async with _port:
        data = await _install(pedal, args)
        held = [(int(n), name) for n, name in HELD.findall(_said(data))] if not data.get("ok") else []
        if held:
            if not {n for n, _ in held} <= set(replace):
                raise Occupied(held)
            data = await _install(pedal, [*args, "--overwrite"])
        if not data.get("ok"):
            raise DeviceError(explain(_said(data), pedal["title"]))
        warning = None
        if restart and pedal["restart"]:
            again = await _install(pedal, ["--restart", "--yes"])
            if not again.get("ok"):                     # the effect is there already: this is not a failure of the write
                warning = "O efeito foi gravado, mas o pedal não reiniciou. Desligue e ligue o pedal para ele aparecer."
    return {"ok": True, "restarted": bool(restart and pedal["restart"] and not warning), "warning": warning}
