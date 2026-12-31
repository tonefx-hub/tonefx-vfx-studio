"""Drive the official Claude CLI login using the assistant's own configuration directory."""
import asyncio
import re
from urllib.parse import urlsplit

from .ai import ASSISTANT, claude_command, stop
from .config import AI_CONFIG

URL = re.compile(r"https://[^\s\x00-\x20\x7f\x1b<>\"']+")
AUTH_HOSTS = {"claude.ai", "console.anthropic.com", "platform.claude.com"}


class ClaudeLogin:
    def __init__(self):
        self.state = "idle"
        self.url = None
        self.error = None
        self.proc = None
        self.task = None

    def as_dict(self):
        return {"state": self.state, "url": self.url, "error": self.error}

    async def start(self):
        if self.state == "waiting":
            return self.as_dict()
        if not ASSISTANT.available():
            raise RuntimeError("Instale o Claude Code CLI para entrar no Claude.")
        if ASSISTANT.current and ASSISTANT.current.status in ("queued", "running"):
            raise RuntimeError("Aguarde a geração do efeito antes de iniciar o login.")
        self.state, self.url, self.error = "waiting", None, None
        try:
            AI_CONFIG.mkdir(parents=True, exist_ok=True)
            self.proc = await asyncio.create_subprocess_exec(
                claude_command(), "auth", "login", env=ASSISTANT._env(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT)
        except OSError:
            self.state, self.error = "failed", "Não foi possível iniciar o login do Claude."
            return self.as_dict()
        self.task = asyncio.create_task(self._watch(self.proc))
        return self.as_dict()

    async def _watch(self, proc):
        async def read():
            tail = ""
            while chunk := await proc.stdout.read(1024):
                tail = (tail + chunk.decode("utf-8", "replace"))[-16384:]
                # Only expose complete URLs from the official sign-in hosts, never the CLI output.
                for match in URL.finditer(tail):
                    if match.end() < len(tail):
                        url = match.group(0)
                        if urlsplit(url).hostname in AUTH_HOSTS:
                            self.url = url
            return await proc.wait()

        try:
            code = await asyncio.wait_for(read(), timeout=600)
            if self.state != "waiting":
                return
            if code == 0 and ASSISTANT.signed_in():
                self.state = "done"
            else:
                self.state, self.error = "failed", "O login não foi concluído. Tente novamente."
        except asyncio.TimeoutError:
            self.state, self.error = "failed", "O login expirou. Tente novamente."
            if proc.returncode is None:
                stop(proc)
                await proc.wait()
        finally:
            self.url = None if self.state != "waiting" else self.url
            if proc.stdin:
                proc.stdin.close()

    async def submit_code(self, code):
        if self.state != "waiting" or not self.proc or self.proc.returncode is not None:
            raise RuntimeError("Inicie o login antes de enviar o código.")
        code = code.strip()
        if not code or len(code) > 4096 or any(ord(c) < 32 for c in code):
            raise RuntimeError("Informe um código de autenticação válido.")
        try:
            self.proc.stdin.write((code + "\n").encode())
            await self.proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            raise RuntimeError("O login já terminou. Tente novamente.") from None
        return self.as_dict()

    async def cancel(self):
        if self.state == "waiting":
            self.state, self.url, self.error = "idle", None, None
            if self.proc and self.proc.returncode is None:
                stop(self.proc)
                await self.proc.wait()
            if self.task:
                await self.task
        return self.as_dict()


LOGIN = ClaudeLogin()
