import asyncio

import pytest
from fastapi.testclient import TestClient

from tonefx_studio import ai, ai_login
from tonefx_studio.app import app


@pytest.mark.parametrize("exit_code,signed_in,expected", [(0, True, "done"), (1, False, "failed"), (0, False, "failed")])
def test_cli_login_stream_and_completion(monkeypatch, tmp_path, exit_code, signed_in, expected):
    async def check():
        class Input:
            data = b""

            def write(self, data):
                self.data += data

            async def drain(self):
                pass

            def close(self):
                pass

        class Process:
            returncode = None

            def __init__(self):
                self.stdout = asyncio.StreamReader()
                self.stdin = Input()

            async def wait(self):
                self.returncode = exit_code
                return exit_code

            def terminate(self):
                self.stdout.feed_eof()

        proc = Process()
        calls = []

        async def spawn(*args, **kwargs):
            calls.append((args, kwargs))
            return proc

        monkeypatch.setattr(ai_login, "AI_CONFIG", tmp_path / "claude")
        monkeypatch.setattr(ai, "AI_CONFIG", tmp_path / "claude")
        monkeypatch.setattr(ai_login.ASSISTANT, "available", lambda: True)
        monkeypatch.setattr(ai_login.ASSISTANT, "signed_in", lambda: signed_in)
        monkeypatch.setattr(ai_login.ASSISTANT, "current", None)
        monkeypatch.setattr(ai_login.asyncio, "create_subprocess_exec", spawn)
        login = ai_login.ClaudeLogin()
        assert (await login.start())["state"] == "waiting"
        await login.start()
        assert len(calls) == 1
        assert calls[0][0] == (ai.claude_command(), "auth", "login")
        assert calls[0][1]["env"]["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude")

        proc.stdout.feed_data(b"https://example.com/untrusted\n\x1b]8;;https://claude.ai/oauth/")
        await asyncio.sleep(0)
        assert login.url is None
        proc.stdout.feed_data(b"authorize?state=test\x07login\n")
        await asyncio.sleep(0)
        assert login.url == "https://claude.ai/oauth/authorize?state=test"
        await login.submit_code("test-code")
        assert proc.stdin.data == b"test-code\n"
        proc.stdout.feed_eof()
        await login.task
        assert login.state == expected
        assert login.url is None
        assert "test-code" not in str(login.as_dict())

    asyncio.run(check())


def test_login_api_requires_mutation_header_and_waiting_process():
    client = TestClient(app, base_url="http://127.0.0.1:8160")
    assert client.post("/api/ai/login/start").status_code == 403
    response = client.post("/api/ai/login/code", json={"code": "test-code"}, headers={"x-tonefx-studio": "1"})
    assert response.status_code == 409
    assert client.get("/api/ai/login").json()["state"] == "idle"


def test_cancel_stops_pending_cli_and_clears_link(monkeypatch, tmp_path):
    async def check():
        class Process:
            returncode = None
            stdin = None
            terminated = False

            def __init__(self):
                self.stdout = asyncio.StreamReader()

            async def wait(self):
                return self.returncode

            def terminate(self):
                self.terminated = True
                self.returncode = -15
                self.stdout.feed_eof()

        proc = Process()

        async def spawn(*args, **kwargs):
            return proc

        monkeypatch.setattr(ai_login, "AI_CONFIG", tmp_path / "claude")
        monkeypatch.setattr(ai_login.ASSISTANT, "available", lambda: True)
        monkeypatch.setattr(ai_login.ASSISTANT, "current", None)
        monkeypatch.setattr(ai_login.asyncio, "create_subprocess_exec", spawn)
        login = ai_login.ClaudeLogin()
        await login.start()
        login.url = "https://claude.ai/oauth/authorize?state=test"
        assert await login.cancel() == {"state": "idle", "url": None, "error": None}
        assert proc.terminated
        assert login.task.done()

    asyncio.run(check())
