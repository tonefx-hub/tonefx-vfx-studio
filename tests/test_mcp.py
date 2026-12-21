import json

from fastapi.testclient import TestClient

from tonefx_studio.app import app

HEADERS = {"x-tonefx-studio": "1", "Accept": "application/json, text/event-stream"}


def test_mcp_connection_and_effect_workflow():
    with TestClient(app, base_url="http://127.0.0.1:8161") as client:
        def rpc(method, params=None):
            response = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1,
                "method": method, "params": params or {}}, headers=HEADERS)
            assert response.status_code == 200, response.text
            return response.json()

        def call(name, args=None):
            result = rpc("tools/call", {"name": name, "arguments": args or {}})["result"]
            assert not result.get("isError"), result
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

        init = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "studio-test", "version": "1"}})
        assert init["result"]["serverInfo"]["name"] == "tonefx-studio"
        assert "tools" in init["result"]["capabilities"]
        notified = client.post("/mcp/", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=HEADERS)
        assert notified.status_code == 202
        names = {t["name"] for t in rpc("tools/list")["result"]["tools"]}
        assert {"list_pedals", "create_effect", "save_effect", "build_effect", "test_effect"} <= names
        assert not {"publish", "delete_effect", "logout", "flash"} & names
        assert "vfx_effect.h" in call("get_sdk")["files"]
        invalid = rpc("tools/call", {"name": "create_effect", "arguments": {
            "title": "Invalid slot", "pedal": "gp150", "block": "NO_SUCH_BLOCK"}})
        assert invalid["result"]["isError"]
        made = call("create_effect", {"title": "MCP Drive", "pedal": "gp150", "block": "DRIVE", "template": "drive"})
        pid = made["id"]
        try:
            assert call("get_effect", {"id": pid})["pedals"] == ["gp150"]
            saved = call("save_effect", {"id": pid, "source": made["source"], "title": "MCP Drive edited"})
            assert saved["title"] == "MCP Drive edited"
            assert call("build_effect", {"id": pid})["ok"]
            tested = call("test_effect", {"id": pid, "recording": "clip-cream"})
            assert tested["ok"], tested
            assert "waveform" not in tested
            assert client.get(tested["preview_path"]).status_code == 200
        finally:
            client.delete(f"/api/projects/{pid}", headers=HEADERS)

        assert client.post("/mcp/", json={"jsonrpc": "2.0", "method": "ping", "id": 1}).status_code == 403
        assert client.post("/mcp/", headers={**HEADERS, "origin": "https://untrusted.example"}, json={}).status_code == 403
        assert client.post("/mcp/", headers={**HEADERS, "host": "untrusted.example"}, json={}).status_code == 403
        assert client.get("/mcp/", headers={**HEADERS, "origin": "https://untrusted.example"}).status_code == 403
