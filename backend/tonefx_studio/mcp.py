"""Local MCP tools, using the same validation and SDK operations as the web editor."""
from contextlib import asynccontextmanager
from functools import wraps
import inspect

from fastapi import HTTPException
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

server = FastMCP(
    "tonefx-studio", stateless_http=True, json_response=True, streamable_http_path="/",
    instructions="""Create guitar effects in C using the installed ToneFX VFX SDK.
Workflow: list_pedals, get_sdk and list_templates; choose a pedal and one of its blocks;
create_effect, edit with save_effect, then build_effect and test_effect. Read build diagnostics
and fix the code until it passes. Descriptions should be in Portuguese. The user listens to
the result and publishes through the Studio interface.""",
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
            try:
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
    """C SDK headers, symbols and parameter limits. Read before writing effect source."""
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


@tool()
async def create_effect(title: str, pedal: str, block: str, template: str = "blank") -> dict:
    """Create an effect for a pedal and block from list_pedals (for example gp150 and DRIVE)."""
    return await api().new_project(api().NewProject(title=title, pedal=pedal, block=block, template=template))


@tool()
def save_effect(id: str, source: str | None = None, manifest: dict | None = None, title: str | None = None) -> dict:
    """Save source and/or manifest parameters. Does not build the effect."""
    return api().save_project(id, api().SaveProject(source=source, manifest=manifest, title=title))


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
