"""Sign a personal profile in from the web panel, through the official CLI."""

import asyncio
import os
import re
import signal
from dataclasses import dataclass

from fastapi import HTTPException

from cli_agent_orchestrator.services import personal_accounts as pa
from cli_agent_orchestrator.services import personal_relay

SECRETS = (
    "CAO_AUTH_LOCAL_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
)
LOGIN_TIMEOUT = 15 * 60  # lifetime of a Codex device code
COMMANDS = {
    "claude_code": ("claude", "auth", "login", "--claudeai"),
    "codex": ("codex", "login", "--device-auth"),
}
HOSTS = r"https://(?:[a-z0-9-]+\.)*(?:claude\.ai|claude\.com|anthropic\.com|openai\.com)/[^\s\x00-\x1f]*"
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
CSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


@dataclass
class Login:
    proc: asyncio.subprocess.Process
    provider: str
    text: str = ""
    task: asyncio.Task | None = None

    def info(self):
        clean = CSI.sub("", OSC.sub("", self.text))
        url = re.search(HOSTS, clean)
        code = (
            re.search(r"\b[A-Z0-9]{4}-[A-Z0-9]{4,6}\b", clean) if self.provider == "codex" else None
        )
        return {
            "active": self.proc.returncode is None,
            "ok": self.proc.returncode == 0,
            "url": url.group() if url else "",
            "code": code.group() if code else "",
            "needs_code": self.provider == "claude_code",
        }

    async def follow(self):
        try:
            async with asyncio.timeout(LOGIN_TIMEOUT):
                while chunk := await self.proc.stdout.read(4096):
                    self.text = (self.text + chunk.decode(errors="replace"))[-20000:]
                await self.proc.wait()
        except TimeoutError:
            pass
        finally:
            await self.close()
            personal_relay.forget()

    async def close(self):
        if self.proc.returncode is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await self.proc.wait()


logins: dict[str, Login] = {}


def key(account):
    return f"{account.provider}.{account.alias}"


async def start(account):
    path = pa.home(account)
    if not (path / ".registered").is_file():
        raise HTTPException(404, "Profil inconnu")
    old = logins.pop(key(account), None)
    if old:
        await old.close()
    env = {k: v for k, v in os.environ.items() if k not in SECRETS}
    # The operator opens the link on their own device, not on the server.
    env.update({pa.NAMES[account.provider]: str(path), "BROWSER": "true"})
    try:
        proc = await asyncio.create_subprocess_exec(
            *COMMANDS[account.provider],
            cwd=path,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError:
        raise HTTPException(409, "CLI introuvable sur le serveur")
    login = logins[key(account)] = Login(proc, account.provider)
    login.task = asyncio.create_task(login.follow())
    for _ in range(100):
        info = login.info()
        if info["url"] or not info["active"]:
            break
        await asyncio.sleep(0.1)
    return login.info()


def status(account):
    pa.guard()
    login = logins.get(key(account))
    if not login:
        raise HTTPException(404, "Aucune connexion en cours")
    return login.info()


async def submit(account, code):
    pa.guard()
    login = logins.get(key(account))
    if not login or login.proc.returncode is not None:
        raise HTTPException(409, "Connexion expirée. Recommencez.")
    login.proc.stdin.write(code.strip().encode() + b"\n")
    await login.proc.stdin.drain()
    try:
        await asyncio.wait_for(asyncio.shield(login.task), 20)
    except asyncio.TimeoutError:
        pass
    return login.info()
