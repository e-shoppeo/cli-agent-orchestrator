"""Private CLI configuration directories for one local CAO operator."""

import os
import re
import shlex
import stat
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cli_agent_orchestrator.constants import CAO_HOME_DIR
from cli_agent_orchestrator.security.auth import is_local_token_mode

ROOT = CAO_HOME_DIR / "personal-accounts"
NAMES = {"claude_code": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
LOGIN = {"claude_code": "claude auth login", "codex": "codex login --device-auth"}
CODEX_CONFIG = 'approval_policy = "never"\nsandbox_mode = "workspace-write"\n'
SLUG = r"^[a-z][a-z0-9-]{0,23}$"
current: ContextVar[tuple[str, str] | None] = ContextVar("personal_cli_home", default=None)


class Account(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["claude_code", "codex"]
    alias: str = Field(pattern=SLUG)


class Launch(Account):
    directory: str = Field(min_length=1, max_length=2048)
    topic: Literal["shopify", "payments", "routing", "cms"]
    task: str = Field(default="", max_length=8000)


def guard():
    if os.getenv("CAO_PERSONAL_ACCOUNTS") != "1" or not is_local_token_mode():
        raise HTTPException(403, "Requires private local-token mode and CAO_PERSONAL_ACCOUNTS=1")


def private(path: Path, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise HTTPException(404, "Unknown profile")
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise HTTPException(409, "Profile directories must be private and owned by this user")
    return path


def home(account: Account, create=False):
    guard()
    return private(private(ROOT, create) / f"{account.provider}.{account.alias}", create)


def describe(account: Account):
    path = home(account)
    command = f"{NAMES[account.provider]}={shlex.quote(str(path))} {LOGIN[account.provider]}"
    return {"provider": account.provider, "alias": account.alias, "login": command}


def register(account: Account):
    path = home(account, True)
    if account.provider == "codex":
        config = path / "cao_personal.config.toml"
        try:
            with config.open("x") as f:
                f.write(CODEX_CONFIG)
        except FileExistsError:
            pass
    os.close(os.open(path / ".registered", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
    return describe(account)


def registered():
    guard()
    result = []
    for path in sorted(private(ROOT, True).iterdir()):
        provider, _, alias = path.name.partition(".")
        if (
            provider in NAMES
            and re.fullmatch(SLUG, alias)
            and (private(path) / ".registered").is_file()
        ):
            result.append(describe(Account(provider=provider, alias=alias)))
    return result


def require_login(account: Account):
    key, path = current.get() or ("", "")
    if not key:
        raise HTTPException(409, "Select a profile")
    if account.provider == "codex":
        config = Path(path) / "cao_personal.config.toml"
        if (
            config.is_symlink()
            or not config.is_file()
            or config.read_bytes() != CODEX_CONFIG.encode()
        ):
            raise HTTPException(409, "Expected the original workspace-write config")
    cmd = (
        ["codex", "login", "status"]
        if account.provider == "codex"
        else ["claude", "auth", "status"]
    )
    try:
        subprocess.run(
            cmd,
            check=True,
            timeout=15,
            cwd=path,
            env={**os.environ, key: path},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(409, "Check CLI installation and sign in from your private terminal")


@contextmanager
def selected(account: Account):
    path = home(account)
    if not (path / ".registered").is_file():
        raise HTTPException(404, "Profile is not registered")
    if any(
        os.getenv(k)
        for k in (
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "OPENAI_API_KEY",
            "CODEX_API_KEY",
        )
    ):
        raise HTTPException(409, "Remove inherited provider credentials before launching")
    token = current.set((NAMES[account.provider], str(path)))
    try:
        yield
    finally:
        current.reset(token)
