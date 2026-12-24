"""Unattended Claude Code and Codex calls, spread over the personal subscriptions.

Each call is one fresh headless CLI process: small context, structured answer, no
permission prompt that would wait for an operator.
"""

import asyncio
import json
import os
import re
import signal
import tempfile
import time
from collections import Counter
from pathlib import Path

from cli_agent_orchestrator.constants import CAO_HOME_DIR
from cli_agent_orchestrator.services import personal_accounts as pa

BASE = CAO_HOME_DIR / "personal-projects"
WORK = Path(os.getenv("CAO_PROJECTS_WORKDIR") or BASE / "work")


def _limit(name, default):
    value = os.getenv(name, "")
    return max(1, min(int(value), 50)) if value.isdigit() else default


# Chosen for a single operator; both can be changed in the service environment.
MAX_AGENTS = _limit("CAO_PROJECTS_MAX_AGENTS", 20)
PER_ACCOUNT = _limit("CAO_PROJECTS_PER_ACCOUNT", 6)
# How long an account rests after its CLI reports an exhausted plan.
COOLDOWN = 30 * 60
ACCOUNT_CACHE = 60  # seconds; each refresh runs one status command per account
# Agents never delegate, commit or publish: that is what bounds a message's cost.
CLAUDE_DENIED = [
    "Agent",
    "Task",
    "Bash(git commit:*)",
    "Bash(git push:*)",
    "Bash(gh:*)",
    "Bash(claude:*)",
    "Bash(codex:*)",
]
QUOTA = re.compile(
    r"(hit|reached|exceeded) your[^.\n]{0,40}\blimit|usage limit|limit reached|rate.?limit|"
    r"out of (extra )?(usage|credits)|quota",
    re.I,
)
SECRETS = (
    "CAO_AUTH_LOCAL_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
)


class Halt(Exception):
    """A stop the operator can act on. The text is shown as is."""


class Quota(Exception):
    pass


class AgentError(Exception):
    pass


def label(account):
    return f"{'Codex' if account.provider == 'codex' else 'Claude'} {account.alias}"


class Pool:
    """Hands out accounts: least busy first, never one whose plan is exhausted."""

    def __init__(self):
        self.running = Counter()
        self.used = Counter()
        self.cooling: dict[str, float] = {}
        self.changed = asyncio.Condition()
        self._accounts: list[pa.Account] = []
        self._read_at = 0.0

    async def accounts(self):
        if not self._accounts or time.monotonic() - self._read_at > ACCOUNT_CACHE:
            rows = await asyncio.to_thread(pa.overview)
            self._accounts = [
                pa.Account(provider=r["provider"], alias=r["alias"])
                for r in rows
                if r["identity"] and not r["duplicate_of"]
            ]
            self._read_at = time.monotonic()
        return self._accounts

    def forget(self):
        self._read_at = 0.0

    async def acquire(self, author=None, excluded=()):
        """A free account. A reviewer comes from the other provider when possible."""
        while True:
            known = [a for a in await self.accounts() if label(a) not in excluded]
            now = time.monotonic()
            ready = [a for a in known if self.cooling.get(label(a), 0) <= now]
            if not ready:
                raise Halt(
                    "Forfaits épuisés ou comptes indisponibles. Relancez plus tard."
                    if known or excluded
                    else "Aucun compte connecté. Connectez un compte Claude ou Codex."
                )
            async with self.changed:
                free = [a for a in ready if self.running[label(a)] < PER_ACCOUNT]
                if free and self.running.total() < MAX_AGENTS:
                    chosen = min(
                        free,
                        key=lambda a: (
                            bool(author) and a.provider == author.provider,
                            bool(author) and a == author,
                            self.running[label(a)],
                            self.used[label(a)],
                        ),
                    )
                    self.running[label(chosen)] += 1
                    self.used[label(chosen)] += 1
                    return chosen
                try:
                    # Bounded, so that an ended cooldown is noticed too.
                    await asyncio.wait_for(self.changed.wait(), 30)
                except asyncio.TimeoutError:
                    pass

    async def release(self, account):
        async with self.changed:
            self.running[label(account)] -= 1
            self.changed.notify_all()

    def exhausted(self, account):
        self.cooling[label(account)] = time.monotonic() + COOLDOWN


pool = Pool()


def environment(account):
    cache = WORK / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in SECRETS}
    for name in pa.NAMES.values():
        env.pop(name, None)
    # A writable shared cache: Codex's sandbox cannot write to the home directory.
    env.update(
        {
            pa.NAMES[account.provider]: str(pa.home(account)),
            "npm_config_cache": str(cache / "npm"),
            "npm_config_store_dir": str(cache / "pnpm"),
            "PIP_CACHE_DIR": str(cache / "pip"),
            "UV_CACHE_DIR": str(cache / "uv"),
            "COMPOSER_CACHE_DIR": str(cache / "composer"),
            "CI": "true",
        }
    )
    return env


def claude_command(schema, write):
    command = ["claude", "-p", "--output-format", "json", "--json-schema", json.dumps(schema)]
    command += ["--no-session-persistence", "--strict-mcp-config", "--setting-sources", "project"]
    command += ["--permission-prompts", "none"]
    if write:
        # "auto" lets the CLI judge each command and refuse dangerous ones.
        return command + ["--permission-mode", "auto", "--disallowedTools", *CLAUDE_DENIED]
    return command + ["--permission-mode", "dontAsk", "--tools", "Read,Grep,Glob"]


def codex_command(schema_file, answer_file, cwd, write):
    command = ["codex", "exec", "--json", "--ephemeral", "--skip-git-repo-check", "-C", str(cwd)]
    command += ["-c", 'approval_policy="never"', "-s", "workspace-write" if write else "read-only"]
    if write:
        roots = json.dumps([str(WORK / "cache")])
        command += ["-c", "sandbox_workspace_write.network_access=true"]
        command += ["-c", f"sandbox_workspace_write.writable_roots={roots}"]
    return command + ["--output-schema", str(schema_file), "-o", str(answer_file), "-"]


def read_claude(out, code):
    try:
        data = json.loads(out)
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    usage = data.get("usage") or {}
    tokens = sum(
        usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "output_tokens")
    )
    answer = data.get("structured_output")
    if code == 0 and not data.get("is_error") and isinstance(answer, dict):
        return answer, tokens
    text = str(data.get("result") or out[-2000:])
    if data.get("api_error_status") == 429 or QUOTA.search(text):
        raise Quota(text[:300])
    raise AgentError(text.strip()[:300] or f"code {code}")


def read_codex(out, answer, code):
    tokens, problem = 0, ""
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage") or {}
            fresh = (usage.get("input_tokens") or 0) - (usage.get("cached_input_tokens") or 0)
            tokens += max(0, fresh) + (usage.get("output_tokens") or 0)
        elif event.get("type") in ("error", "turn.failed"):
            problem = str(event.get("message") or (event.get("error") or {}).get("message") or "")
    try:
        parsed = json.loads(answer)
    except ValueError:
        parsed = None
    if code == 0 and isinstance(parsed, dict):
        return parsed, tokens
    if QUOTA.search(problem):
        raise Quota(problem[:300])
    raise AgentError(problem[:300] or f"code {code}")


async def run(account, cwd, prompt, schema, write, timeout):
    """One CLI process. Returns (answer, tokens); the process group never outlives it."""
    with tempfile.TemporaryDirectory(prefix="cao-agent-") as scratch:
        answer_file = Path(scratch) / "answer.json"
        if account.provider == "codex":
            schema_file = Path(scratch) / "schema.json"
            schema_file.write_text(json.dumps(schema))
            command = codex_command(schema_file, answer_file, cwd, write)
        else:
            command = claude_command(schema, write)
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                cwd=cwd,
                env=environment(account),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            raise Halt(f"{command[0]} est introuvable sur le serveur.")
        try:
            out, _ = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout)
        except asyncio.TimeoutError:
            raise AgentError(f"délai de {timeout // 60} minutes dépassé")
        finally:
            # Also ends a dev server or watcher the agent left behind.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
        text = out.decode(errors="replace")
        if account.provider == "codex":
            answer = answer_file.read_text() if answer_file.is_file() else ""
            return read_codex(text, answer, proc.returncode)
        return read_claude(text, proc.returncode)


async def call(cwd, prompt, schema, *, write, timeout, author=None, on_account=None):
    """Run on a free account and move to another one when a plan is exhausted.

    An account is tried once per call, so the number of processes is bounded.
    Returns (answer, tokens, account).
    """
    excluded: list[str] = []
    failures = 0
    while True:
        account = await pool.acquire(author, excluded)
        try:
            if on_account:
                on_account(account)
            answer, tokens = await run(account, cwd, prompt, schema, write, timeout)
            return answer, tokens, account
        except Quota:
            pool.exhausted(account)
        except AgentError as exc:
            failures += 1
            if failures == 2 or len(await pool.accounts()) <= len(excluded) + 1:
                raise Halt(f"{label(account)} : {exc}")
        finally:
            await pool.release(account)
        excluded.append(label(account))
