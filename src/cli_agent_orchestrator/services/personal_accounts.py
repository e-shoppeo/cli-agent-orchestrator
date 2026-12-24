"""Private CLI configuration directories for one local CAO operator."""

import base64
import json
import os
import re
import shlex
import stat
import subprocess
from concurrent.futures import ThreadPoolExecutor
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
# Local give-up for a CLI status command that reads its own files; nothing to derive from.
STATUS_TIMEOUT = 15
SLUG = r"^[a-z][a-z0-9-]{0,23}$"
current: ContextVar[tuple[str, str] | None] = ContextVar("personal_cli_home", default=None)
# True for a terminal that takes part in delegation and so needs CAO's own bearer.
delegates: ContextVar[bool] = ContextVar("personal_cli_delegates", default=False)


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
    else:
        # A new profile otherwise stops on the theme picker, which no agent answers.
        try:
            with (path / ".claude.json").open("x") as f:
                json.dump({"hasCompletedOnboarding": True}, f)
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


def identity(account: Account):
    """Return who is signed in to this profile, or None when nobody is.

    ``key`` is equal for two profiles exactly when they use the same subscription.
    """
    path = home(account)
    try:
        if account.provider == "codex":
            tokens = json.loads((path / "auth.json").read_text())["tokens"]
            payload = tokens["id_token"].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            key = (tokens["account_id"], claims["sub"])
            label, plan = claims.get("email"), ""
        else:
            out = subprocess.run(
                ["claude", "auth", "status"],
                check=True,
                timeout=STATUS_TIMEOUT,
                cwd=path,
                env={**os.environ, "CLAUDE_CONFIG_DIR": str(path)},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ).stdout
            data = json.loads(out)
            if not data["loggedIn"] or Path(data["configDirectory"]).resolve() != path.resolve():
                return None
            key = (data["orgId"], data["email"])
            label, plan = data["email"], data.get("subscriptionType")
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, IndexError):
        return None
    if not all(isinstance(part, str) and part for part in key):
        return None
    return {"key": key, "label": label or "", "plan": plan or ""}


def identities(accounts):
    if not accounts:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(identity, accounts))


def overview():
    """Registered profiles with the subscription each one is signed in to."""
    rows = registered()
    found = identities([Account(provider=r["provider"], alias=r["alias"]) for r in rows])
    seen: dict[tuple, str] = {}
    for row, who in zip(rows, found):
        row.update(identity="", plan="", duplicate_of="")
        if who:
            key = (row["provider"], who["key"])
            row.update(identity=who["label"], plan=who["plan"], duplicate_of=seen.get(key, ""))
            seen.setdefault(key, row["alias"])
    return rows


def require_distinct(account: Account):
    """Refuse to start when another profile already uses the same subscription."""
    others = [
        Account(provider=r["provider"], alias=r["alias"])
        for r in registered()
        if r["provider"] == account.provider and r["alias"] != account.alias
    ]
    mine, *rest = identities([account, *others])
    if not mine:
        raise HTTPException(
            409, f"Abonnement du profil {account.alias} non vérifiable. Reconnectez-le."
        )
    for other, who in zip(others, rest):
        if who and who["key"] == mine["key"]:
            raise HTTPException(
                409,
                f"Les profils {account.alias} et {other.alias} utilisent le même abonnement. "
                f"Reconnectez {account.alias} avec un autre compte ou masquez l'un des deux.",
            )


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
            timeout=STATUS_TIMEOUT,
            cwd=path,
            env={**os.environ, key: path},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(409, "Check CLI installation and sign in from your private terminal")
    require_distinct(account)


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
