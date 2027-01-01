import asyncio
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from zipfile import ZipFile

import pytest
import uvicorn
from fastapi.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tonefx_studio import app as studio_api
from tonefx_studio import mcp as studio_mcp
from tonefx_studio.desktop_bundle import build


def test_download_has_complete_bundle_and_current_port(monkeypatch):
    monkeypatch.setattr(studio_api, "HOST", "127.0.0.1")
    monkeypatch.setattr(studio_api, "PORT", 9123)
    client = TestClient(studio_api.app, base_url="http://127.0.0.1:9123")
    response = client.get("/api/mcp/desktop-extension")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="tonefx-studio.mcpb"'
    assert response.headers["cache-control"] == "no-store"
    with ZipFile(io.BytesIO(response.content)) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["user_config"]["studio_url"]["default"] == "http://127.0.0.1:9123/mcp/"
        assert manifest["server"]["type"] == "node"
        assert manifest["server"]["entry_point"] in bundle.namelist()
        assert manifest["server"]["mcp_config"]["env"] == {"TONEFX_STUDIO_URL": "${user_config.studio_url}"}
        assert bundle.testzip() is None


@pytest.fixture
def local_studio(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "TONEFX_STUDIO_HOME": str(tmp_path / "home"),
           "TONEFX_STUDIO_WORKSPACE": str(tmp_path / "workspace"), "TONEFX_STUDIO_PORT": str(port)}
    with (tmp_path / "server.log").open("w+") as log:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "tonefx_studio.app:app", "--host", "127.0.0.1", "--port", str(port)],
                                env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    log.seek(0)
                    pytest.fail(log.read())
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                pytest.fail("The temporary Studio did not start")
            yield port
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is needed to test the Desktop connector")
def test_packaged_connector_with_official_mcp_client(local_studio, tmp_path):
    with ZipFile(io.BytesIO(build("127.0.0.1", local_studio))) as bundle:
        bundle.extractall(tmp_path / "extension")
        manifest = json.loads(bundle.read("manifest.json"))
    script = tmp_path / "extension" / manifest["server"]["entry_point"]

    async def check():
        params = StdioServerParameters(command=shutil.which("node"), args=[str(script)],
            env={"TONEFX_STUDIO_URL": manifest["user_config"]["studio_url"]["default"]})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.serverInfo.name == "tonefx-studio"
                tools = await session.list_tools()
                assert {"create_effect", "save_effect", "build_effect", "test_effect"} <= {tool.name for tool in tools.tools}
                sdk, pedals = await asyncio.gather(session.call_tool("get_sdk", {}), session.call_tool("list_pedals", {}))
                assert not sdk.isError and not pedals.isError
                sdk_data = sdk.structuredContent or json.loads(sdk.content[0].text)
                assert "vfx_effect.h" in sdk_data["files"]
                invalid = await session.call_tool("get_effect", {"id": "does-not-exist"})
                assert invalid.isError

    asyncio.run(check())


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is needed to test the Desktop connector")
def test_connector_rejects_nonlocal_addresses(tmp_path):
    with ZipFile(io.BytesIO(build("127.0.0.1", 8161))) as bundle:
        bundle.extractall(tmp_path)
    result = subprocess.run([shutil.which("node"), str(tmp_path / "server" / "connector.cjs")], input="", capture_output=True,
                            text=True, timeout=5, env={**os.environ, "TONEFX_STUDIO_URL": "https://example.com/mcp/"})
    assert result.returncode == 1
    assert not result.stdout
    assert "deve ser local" in result.stderr


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is needed to test the Desktop connector")
def test_tools_are_known_while_the_studio_is_closed(tmp_path):
    """Claude asks for the tools once, when it starts: they must be there even if the Studio is opened later"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with ZipFile(io.BytesIO(build("127.0.0.1", port))) as bundle:
        bundle.extractall(tmp_path)

    async def check():
        params = StdioServerParameters(command=shutil.which("node"), args=[str(tmp_path / "server" / "connector.cjs")],
                                       env={"TONEFX_STUDIO_URL": f"http://127.0.0.1:{port}/mcp/"})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert "ToneFX Studio" in init.instructions
                assert {t.name for t in (await session.list_tools()).tools} == {t.name for t in await studio_mcp.server.list_tools()}
                closed = await session.call_tool("list_pedals", {})
                assert closed.isError and "open the ToneFX VFX Studio" in closed.content[0].text

                # opened afterwards: the same session works
                server = uvicorn.Server(uvicorn.Config(studio_api.app, host="127.0.0.1", port=port, log_level="error"))
                task = asyncio.create_task(server.serve())
                while not server.started:
                    await asyncio.sleep(0.05)
                try:
                    pedals = await session.call_tool("list_pedals", {})
                    assert not pedals.isError, pedals
                finally:
                    server.should_exit = True
                    await task
    asyncio.run(check())
