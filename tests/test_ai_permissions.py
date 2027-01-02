"""What the built-in assistant may use: the Studio's MCP tools that only read, and no other MCP server."""
import asyncio
import json
from types import SimpleNamespace

from tonefx_studio import ai, config, mcp


def args(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "PORT", 8199)
    monkeypatch.setattr(ai.references, "of", lambda pid: ([], []))
    return ai.ASSISTANT._args(SimpleNamespace(pid="fx", prompt="a boost", followup=False))


def after(a, flag):
    rest = a[a.index(flag) + 1:]
    return rest[:next((i for i, x in enumerate(rest) if x.startswith("--")), len(rest))]


def test_every_studio_tool_is_either_read_or_hidden():
    """a new tool in mcp.py must be put in one of the lists, or the assistant tries it and is refused"""
    tools = asyncio.run(mcp.server.list_tools())
    assert {t.name for t in tools if t.annotations.readOnlyHint} == set(ai.MCP_READ)
    assert {t.name for t in tools if not t.annotations.readOnlyHint} == set(ai.MCP_HIDDEN)


def test_only_reading_is_allowed(monkeypatch, tmp_path):
    a = args(monkeypatch, tmp_path)
    allowed = [x for x in after(a, "--allowedTools") if x.startswith("mcp__")]
    assert allowed == ai.mcp_tools(ai.MCP_READ)
    assert after(a, "--disallowedTools") == ai.mcp_tools(ai.MCP_HIDDEN)


def test_only_the_studio_server_is_loaded(monkeypatch, tmp_path):
    a = args(monkeypatch, tmp_path)
    assert "--strict-mcp-config" in a
    [path] = after(a, "--mcp-config")
    with open(path, encoding="utf-8") as f:
        servers = json.load(f)["mcpServers"]
    assert list(servers) == ["tonefx-studio"] and servers["tonefx-studio"]["url"] == "http://127.0.0.1:8199/mcp/"


def test_both_ais_are_told_to_follow_the_sample_rate(monkeypatch):
    monkeypatch.setattr(ai.references, "of", lambda pid: ([], []))
    task = ai.ASSISTANT._task(SimpleNamespace(pid="fx", prompt="a 100% wet delay"))
    for text in (task, mcp.server.instructions):
        assert all(word in text for word in ("env->rate", "VFX_RATE(s->rate)", "44100", "48000", "VFX_MAX_RATE"))
    assert "a 100% wet delay" in task
