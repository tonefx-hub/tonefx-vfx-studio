import json
import os

from tonefx_studio.workspace import initialize


def test_initialize_workspace_creates_connection_and_updates_port(tmp_path):
    workspace = tmp_path / "workspace"
    initialize(workspace, "0.0.0.0", 8161)
    path = workspace / ".mcp.json"
    config = json.loads(path.read_text())
    entry = config["mcpServers"]["tonefx-studio"]
    assert entry == {"type": "http", "url": "http://127.0.0.1:8161/mcp/", "headers": {"x-tonefx-studio": "1"}}
    config["mcpServers"]["other"] = {"command": "another-server"}
    config["otherSetting"] = {"keep": True}
    entry["headers"]["custom-header"] = "keep"
    path.write_text(json.dumps(config))
    initialize(workspace, "::", 9000)
    after = json.loads(path.read_text())
    assert after["mcpServers"]["tonefx-studio"]["url"] == "http://[::1]:9000/mcp/"
    assert after["mcpServers"]["tonefx-studio"]["headers"]["custom-header"] == "keep"
    assert after["mcpServers"]["other"] == config["mcpServers"]["other"]
    assert after["otherSetting"] == config["otherSetting"]
    modified = path.stat().st_mtime_ns
    initialize(workspace, "::", 9000)
    assert path.stat().st_mtime_ns == modified


def test_existing_custom_and_invalid_configurations_are_preserved(tmp_path):
    path = tmp_path / ".mcp.json"
    for text in ['{invalid', '[]', '{"mcpServers": []}',
                 '{"mcpServers": {"tonefx-studio": {"command": "custom"}}}']:
        path.write_text(text)
        initialize(tmp_path, "127.0.0.1", 8161)
        assert path.read_text() == text


def test_cli_port_is_available_during_startup(monkeypatch):
    from tonefx_studio.__main__ import main
    import uvicorn
    monkeypatch.setenv("TONEFX_STUDIO_PORT", "8161")
    monkeypatch.setenv("TONEFX_STUDIO_HOST", "127.0.0.1")
    calls = []

    def run(app, **kwargs):
        calls.append((kwargs["port"], os.environ["TONEFX_STUDIO_PORT"]))

    monkeypatch.setattr(uvicorn, "run", run)
    main(["--no-open", "--no-sdk-update"])
    main(["--no-open", "--no-sdk-update", "--port", "9000"])
    assert calls == [(8161, "8161"), (9000, "9000")]
