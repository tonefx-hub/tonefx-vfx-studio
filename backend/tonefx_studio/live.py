"""What ties an agent connected through MCP to the editor on the screen: which effect is open, and telling the editor that it
changed. The editor keeps one stream per open effect (GET /api/projects/<id>/live), so an effect is open while its stream is.
Changes are seen in the files, so an agent that edits them directly in the workspace refreshes the editor too."""
import asyncio
import json
from contextlib import contextmanager

from . import projects

EVERY = 0.4                                  # seconds between looks at the files
KEEP_ALIVE = 15.0                            # a comment now and then, so a closed connection is noticed
_open: list[tuple[object, str]] = []         # the open editors, the last opened at the end
_busy: dict[str, list[str]] = {}             # pid -> the MCP tools running on it


def open_effects() -> list[str]:
    """ids of the effects open in an editor, the last opened first"""
    return list(dict.fromkeys(pid for _, pid in reversed(_open)))


@contextmanager
def working(pid: str, tool: str):
    """an agent's tool is changing, building or testing this effect: the editor shows it"""
    _busy.setdefault(pid, []).append(tool)
    try:
        yield
    finally:
        _busy[pid].remove(tool)
        if not _busy[pid]:
            del _busy[pid]


def stamp(pid: str) -> tuple:
    d = projects.folder(pid)
    sources = projects._read_manifest(d).get("sources") or ["effect.c"]
    def when(path):
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    return tuple(when(p) for p in (d / "manifest.json", d / sources[0], projects._report_path(pid)))


async def stream(pid: str, disconnected):
    me = (object(), pid)
    _open.append(me)
    last, quiet = None, 0.0
    try:
        while not await disconnected():
            try:
                now = (stamp(pid), (_busy.get(pid) or [None])[-1])
            except projects.NotFound:
                return                       # deleted
            except (OSError, ValueError):
                now = last                   # caught in the middle of a write: look again
            if now != last and now is not None:
                last, quiet = now, 0.0
                yield "data: %s\n\n" % json.dumps({"rev": "-".join(map(str, now[0])), "tool": now[1]})
            elif quiet >= KEEP_ALIVE:
                quiet = 0.0
                yield ": still here\n\n"
            await asyncio.sleep(EVERY)
            quiet += EVERY
    finally:
        _open.remove(me)
