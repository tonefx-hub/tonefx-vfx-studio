"""The link between an MCP agent and the open editor: which effect is open, and the events that refresh the editor."""
import asyncio
import json

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from tonefx_studio import live, mcp, projects


@pytest.fixture
def effect():
    pid = asyncio.run(projects.create("Live test", "gain"))["id"]
    yield pid
    projects.delete(pid)


async def never():
    return False


def event(text):
    return json.loads(text.removeprefix("data: "))


def test_open_effect_and_events(effect, monkeypatch):
    monkeypatch.setattr(live, "EVERY", 0.01)

    async def go():
        assert (await mcp.get_open_effect())["open"] is False
        s = live.stream(effect, never)
        first = event(await anext(s))
        opened = await mcp.get_open_effect()
        assert opened["open"] and opened["effect"]["id"] == effect and opened["also_open"] == []

        await mcp.edit_effect(effect, "static int init(", "/* agent */\nstatic int init(")
        second = event(await asyncio.wait_for(anext(s), 5))
        assert second["rev"] != first["rev"]
        assert "/* agent */" in projects.get(effect)["source"]

        with live.working(effect, "build_effect"):
            assert event(await asyncio.wait_for(anext(s), 5))["tool"] == "build_effect"
        assert event(await asyncio.wait_for(anext(s), 5))["tool"] is None
        await s.aclose()
        assert live.open_effects() == [] and live._busy == {}
    asyncio.run(go())


def test_edit_needs_one_match(effect):
    before = projects.get(effect)["source"]
    for old in ("", "not in the code", "state"):
        with pytest.raises(ToolError, match="read the effect again"):
            asyncio.run(mcp.edit_effect(effect, old, "x"))
    assert projects.get(effect)["source"] == before
