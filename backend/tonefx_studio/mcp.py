"""Local MCP tools, using the same validation and SDK operations as the web editor."""
from contextlib import asynccontextmanager, nullcontext
from functools import wraps
import inspect

from fastapi import HTTPException
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from . import live
from .sdk import RATE_RULE

server = FastMCP(
    "tonefx-studio", stateless_http=True, json_response=True, streamable_http_path="/",
    instructions="""This server is the ToneFX Studio (ToneFX VFX Studio) on the person's computer. For any request about ToneFX Studio, or to create or
change a guitar effect (reverb, delay, drive...) for a pedal, use these tools directly. Do not look for the program, a project or
files on the computer: everything is here. It creates and edits effects in C with the ToneFX VFX SDK, together with the person.

Which effect: when the person says "this effect", "the open code" or names none, call get_open_effect. It returns what is open in
the editor, with its current source and last build. If nothing is open, use list_effects, or ask.

Editing an effect:
1. Read it right before changing it (get_open_effect or get_effect): the person may have typed since your last read. Read get_sdk
   once before writing code.
2. Change parts with edit_effect; use save_effect only to rewrite the whole source. Do not undo changes you did not make.
   The knobs are the params block in the C source: change them there.
3. build_effect. Read the diagnostics, fix and build again until ok is true.
4. test_effect with a clip from list_recordings and check the statistics (silence, clipping, level).
5. Say in a few words what changed and ask the person to listen.
The editor follows you: each save, edit and build shows up there by itself. Do not ask the person to reload or paste code. Make
small steps, so they can follow.

Creating an effect: list_pedals, get_sdk and list_templates; choose a pedal and one of its blocks; create_effect; then edit as above.

""" + RATE_RULE + """

Descriptions should be in Portuguese. The person publishes through the Studio interface.""",
    transport_security=TransportSecuritySettings(
        allowed_hosts=["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*", "[::1]", "[::1]:*"],
        allowed_origins=["http://localhost", "http://localhost:*", "http://127.0.0.1", "http://127.0.0.1:*", "http://[::1]", "http://[::1]:*"],
    ),
)


@asynccontextmanager
async def lifespan(app):
    from .config import HOST, PORT, WORKSPACE
    from .workspace import initialize
    initialize(WORKSPACE, HOST, PORT)
    async with server.session_manager.run():
        yield


def tool(*, readonly=False):
    def register(fn):
        @wraps(fn)
        async def call(*args, **kwargs):
            pid = None if readonly else inspect.signature(fn).bind(*args, **kwargs).arguments.get("id")
            try:
                with live.working(pid, fn.__name__) if pid else nullcontext():
                    result = fn(*args, **kwargs)
                    return await result if inspect.isawaitable(result) else result
            except HTTPException as e:
                detail = e.detail
                raise ToolError(detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail)) from None
        server.tool(annotations=ToolAnnotations(readOnlyHint=readonly, destructiveHint=False))(call)
        return call
    return register


def api():
    from . import app
    return app


@tool(readonly=True)
def list_pedals() -> list[dict]:
    """Supported pedals, block identifiers and code/memory limits from the installed SDK."""
    return api().pedal_list()


@tool(readonly=True)
def get_sdk() -> dict:
    """C SDK headers, symbols and parameter limits. Read before writing effect source.
    The effect must work at 44100 and 48000 Hz: compute with VFX_RATE(s->rate), never a fixed rate."""
    return api().sdk_info()


@tool(readonly=True)
def list_templates() -> list[dict]:
    """Templates accepted by create_effect."""
    return api().templates()


@tool(readonly=True)
def list_effects() -> list[dict]:
    """Effects in the local Studio workspace and their last build state."""
    return api().list_projects()


@tool(readonly=True)
def get_effect(id: str) -> dict:
    """Read an effect's C source, manifest, parameters and build report."""
    return api().get_project(id)


@tool(readonly=True)
def get_open_effect() -> dict:
    """The effect open in the Studio's editor now: source, manifest, parameters and build report. Use it when the person says
    "this effect" or "the open code". `also_open` lists the ids open in other windows."""
    ids = live.open_effects()
    if not ids:
        return {"open": False, "message": "No effect is open in the editor. Use list_effects, or ask the person to open one."}
    return {"open": True, "effect": api().get_project(ids[0]), "also_open": ids[1:]}


@tool()
async def create_effect(title: str, pedal: str, block: str, template: str = "blank") -> dict:
    """Create a guitar effect (reverb, delay, drive, modulation...) in the ToneFX Studio, for a pedal and block from list_pedals (for example gp150 and DRIVE)."""
    return await api().new_project(api().NewProject(title=title, pedal=pedal, block=block, template=template))


@tool()
def save_effect(id: str, source: str | None = None, manifest: dict | None = None, title: str | None = None) -> dict:
    """Save the whole source and/or the manifest. It replaces what is there: read the effect right before. Does not build."""
    return api().save_project(id, api().SaveProject(source=source, manifest=manifest, title=title))


@tool()
def edit_effect(id: str, old_text: str, new_text: str) -> dict:
    """Replace one part of the effect's C source and save. old_text must be in the current source exactly once: include enough
    lines around it. Prefer this to save_effect: what the person changed elsewhere is kept. Does not build the effect."""
    source = api().get_project(id)["source"]
    found = source.count(old_text) if old_text else 0
    if found != 1:
        raise ToolError("old_text was found %d times in the current source, it must be there once: read the effect again" % found)
    return api().save_project(id, api().SaveProject(source=source.replace(old_text, new_text)))


@tool()
async def validate_effect(id: str) -> dict:
    """Check the effect using the SDK and return its diagnostics."""
    return await api().validate(id)


@tool()
async def build_effect(id: str) -> dict:
    """Compile the effect through the SDK. Read diagnostics and fix errors before testing."""
    return await api().build(id)


@tool(readonly=True)
def list_recordings() -> list[dict]:
    """Available guitar clips for test_effect."""
    return api().recordings()


@tool()
async def test_effect(id: str, recording: str, knobs: dict[str, float] | None = None) -> dict:
    """Render a guitar clip through the effect. Returns audio statistics and a local preview path."""
    result = await api().render(id, api().RenderReq(recording=recording, knobs=knobs or {}))
    result = {key: value for key, value in result.items() if key != "waveform"}
    if result.get("ok") and result.get("id"):
        from urllib.parse import quote
        result["preview_path"] = f"/api/projects/{quote(id, safe='')}/renders/{quote(result['id'], safe='')}/audio"
    return result
