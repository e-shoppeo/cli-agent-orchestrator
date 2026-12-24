"""Gives each Claude Code and Codex terminal a subscription, and another when it runs out.

Subscriptions are used first, the least busy one each time. API keys come last, in the
order api-1, api-2, api-3...

A conversation never moves to another account: Claude Code asks a person before it shares
one. A worker that stops is reported to its manager, which gives the task to another. The
manager itself starts a new conversation, in the same terminal, from the shared memory.
"""

import asyncio
import json
import logging
import os
import re
import shlex
import subprocess
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

from cli_agent_orchestrator.models.inbox import OrchestrationType
from cli_agent_orchestrator.security.auth import is_local_token_mode
from cli_agent_orchestrator.services import personal_accounts as pa
from cli_agent_orchestrator.services import personal_credits

logger = logging.getLogger(__name__)

PERIOD = 20  # seconds between two looks at the terminals
REST = 3600  # how long an exhausted seat rests when its message gives no time
CACHE = 60  # seconds; each refresh runs one status command per account
TAIL = 256 * 1024  # bytes of a conversation file read to find its last message
API = "api."
CONTINUE = "Ton forfait est de nouveau disponible. Reprends là où tu en étais."
RESTART = (
    "[Changement de compte] Tu continues dans une conversation neuve. Lis la mémoire avec "
    "memory_recall, puis l'état des agents avec get_session_info. Résume en quelques lignes "
    "où on en est, puis continue ce qui était déjà demandé."
)
LIMIT = re.compile(
    r"(hit|reached) your[^.\n]{0,40}\blimit|usage limit|credit balance (is )?too low", re.I
)
RESETS = re.compile(
    r"resets (?:([A-Z][a-z]{2}) (\d{1,2}),? (?:at )?)?(\d{1,2})(?::(\d\d))?(am|pm) \(([\w/+-]+)\)"
)


class Seat(NamedTuple):
    name: str
    variable: str
    path: Path


resting: dict[str, float] = {}
starting: Counter = Counter()
told: set[str] = set()
_known: tuple[float, list] = (0.0, [])


def enabled():
    return os.getenv("CAO_PERSONAL_ACCOUNTS") == "1" and is_local_token_mode()


def forget():
    global _known
    _known = (0.0, [])


def _accounts():
    global _known
    if time.monotonic() - _known[0] > CACHE or not _known[1]:
        _known = (time.monotonic(), pa.overview())
    return _known[1]


def _rules(path):
    """The operator's own instructions apply under every account."""
    rules, own = Path.home() / ".claude" / "CLAUDE.md", path / "CLAUDE.md"
    if rules.is_file() and not own.exists() and not own.is_symlink():
        own.symlink_to(rules)


def _keys():
    seats = []
    for slot in personal_credits.slots():
        path = pa.private(pa.ROOT / (API + slot), True)
        helper = "cat " + shlex.quote(str(personal_credits.ROOT / slot))
        for name, value in (
            (".claude.json", {"hasCompletedOnboarding": True}),
            ("settings.json", {"apiKeyHelper": helper}),
        ):
            if not (path / name).exists():
                (path / name).write_text(json.dumps(value))
        seats.append(Seat(API + slot, "CLAUDE_CONFIG_DIR", path))
    return seats


def choose(provider, only_plans=False):
    """The seat for a new terminal, or None when this provider has no account here."""
    now = time.time()
    rows = [r for r in _accounts() if r["provider"] == provider]
    plans = [
        Seat(name, pa.NAMES[provider], pa.ROOT / name)
        for r in rows
        if r["identity"] and not r["duplicate_of"]
        for name in [f"{provider}.{r['alias']}"]
    ]
    free = [s for s in plans if resting.get(s.name, 0) <= now]
    if free:
        busy = Counter(row["seat"] for row in terminals())
        return min(free, key=lambda s: busy[s.name] + starting[s.name])
    if only_plans:
        return None
    if rows and not plans:
        # Never spend API credit because a sign-in expired.
        raise ValueError("Aucun compte connecté. Reconnectez-le dans Agents → Mes comptes.")
    keys = _keys() if provider == "claude_code" else []
    for seat in keys:
        if resting.get(seat.name, 0) <= now:
            return seat
    if plans or keys:
        other = "dev-codex" if provider == "claude_code" else "dev-claude"
        raise ValueError(f"Tous les forfaits et clés sont épuisés ici. Essayez {other}.")
    return None


def terminals():
    """Every terminal that was given a seat."""
    from cli_agent_orchestrator.clients.database import (
        LaunchRecordModel,
        SessionLocal,
        TerminalModel,
    )

    with SessionLocal() as db:
        launched = LaunchRecordModel.terminal_id, LaunchRecordModel.provider_session_id
        open_now = db.query(TerminalModel.id)
        # Oldest first: a terminal id can be used again, and the last launch counts.
        conversations = dict(
            db.query(*launched)
            .filter(LaunchRecordModel.terminal_id.in_(open_now))
            .order_by(LaunchRecordModel.id)
            .all()
        )
        rows = [
            {
                "id": str(t.id),
                "session": t.tmux_session,
                "window": t.tmux_window,
                "provider": t.provider,
                "caller": t.caller_id,
                "model": t.model,
                "tools": json.loads(t.allowed_tools) if t.allowed_tools else None,
                "profile": t.agent_profile,
                "directory": t.working_directory,
                "conversation": conversations.get(t.id),
                "metadata": json.loads(t.metadata_json) if t.metadata_json else {},
            }
            for t in db.query(TerminalModel).all()
        ]
    # The metadata wins: a manager that changed account also changed conversation.
    return [row | row["metadata"] for row in rows if row["metadata"].get("seat")]


def _record(terminal_id, seat, **more):
    from cli_agent_orchestrator.clients.database import (
        get_terminal_metadata,
        update_terminal_metadata,
    )

    row = get_terminal_metadata(terminal_id) or {}
    update_terminal_metadata(terminal_id, (row.get("metadata") or {}) | {"seat": seat.name} | more)


@contextmanager
def _seated(seat):
    if seat.variable == "CLAUDE_CONFIG_DIR":
        _rules(seat.path)
    tokens = pa.current.set((seat.variable, str(seat.path))), pa.delegates.set(True)
    starting[seat.name] += 1
    try:
        yield
    finally:
        starting[seat.name] -= 1
        pa.current.reset(tokens[0])
        pa.delegates.reset(tokens[1])


async def launch(provider, create):
    """Run ``create()``, which makes one terminal, on a chosen seat."""
    if provider not in pa.NAMES or pa.current.get() or not enabled():
        return await create()
    seat = await asyncio.to_thread(choose, provider)
    if not seat:
        return await create()
    with _seated(seat):
        terminal = await create()
        await asyncio.to_thread(_record, terminal.id, seat)
        return terminal


def reset_time(text, now):
    """When the CLI says that the limit ends; one rest period when it does not say."""
    found = RESETS.search(text)
    if not found:
        return now + REST
    month, day, hour, minute, half, zone = found.groups()
    try:
        here = datetime.fromtimestamp(now, ZoneInfo(zone))
        end = here.replace(
            hour=int(hour) % 12 + (12 if half == "pm" else 0),
            minute=int(minute or 0),
            second=0,
            microsecond=0,
        )
        if month:
            end = end.replace(month=datetime.strptime(month, "%b").month, day=int(day))
            if end < here - timedelta(days=30):
                end = end.replace(year=end.year + 1)
        elif end <= here:
            end += timedelta(days=1)
    except (ValueError, KeyError, OSError):
        return now + REST
    return end.timestamp()


def limit_reached(seat, conversation):
    """When the exhausted plan resets, if that is what stopped this conversation."""
    if not conversation:
        return None
    file = next((pa.ROOT / seat / "projects").glob(f"*/{conversation}.jsonl"), None)
    if not file:
        return None
    with file.open("rb") as f:
        f.seek(max(0, file.stat().st_size - TAIL))
        lines = f.read().decode(errors="replace").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("type") not in ("user", "assistant") or entry.get("isSidechain"):
            continue
        if not entry.get("isApiErrorMessage"):
            return None
        text = json.dumps(entry["message"]["content"], ensure_ascii=False)
        if not LIMIT.search(text):
            return None
        at = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
        return reset_time(text, at)
    return None


def _tmux(*args):
    return subprocess.run(
        args, check=False, capture_output=True, text=True, timeout=pa.STATUS_TIMEOUT
    ).stdout.strip()


async def _move(row, seat):
    """Restart a manager on another seat, in a new conversation of the same terminal."""
    from cli_agent_orchestrator.backends.registry import get_backend
    from cli_agent_orchestrator.providers.manager import provider_manager
    from cli_agent_orchestrator.services.status_monitor import status_monitor
    from cli_agent_orchestrator.services.terminal_service import send_input

    provider = provider_manager.get_provider(row["id"])
    await asyncio.to_thread(_rules, seat.path)
    target = f"={row['session']}:{row['window']}"
    shell = await asyncio.to_thread(_tmux, "tmux", "display", "-p", "-t", target, "#{pane_pid}")
    if not shell.isdigit():
        return
    for signal in ("-TERM", "-KILL"):
        await asyncio.to_thread(_tmux, "pkill", signal, "-P", shell)
        for _ in range(20):
            if not await asyncio.to_thread(_tmux, "pgrep", "-P", shell):
                break
            await asyncio.sleep(0.5)
    status_monitor.reset_buffer(row["id"])
    await asyncio.to_thread(
        get_backend().send_keys,
        row["session"],
        row["window"],
        f"stty sane; clear; export {seat.variable}={shlex.quote(str(seat.path))}",
    )
    conversation = str(uuid.uuid4())
    await asyncio.to_thread(_record, row["id"], seat, conversation=conversation)
    await provider.relaunch(conversation, row["model"], row["tools"])
    logger.info("Terminal %s continues on %s", row["id"], seat.name)
    await asyncio.to_thread(
        send_input, row["id"], RESTART, orchestration_type=OrchestrationType.SEND_MESSAGE
    )


def _codex_stopped(row):
    from cli_agent_orchestrator.backends.registry import get_backend

    screen = get_backend().get_history(row["session"], row["window"], visible_only=True)
    lines = [line for line in screen.splitlines() if line.strip()][-15:]
    return any(re.match(r"\W*You've (hit|reached) your usage limit", line) for line in lines)


async def _tell_manager(row, until):
    from cli_agent_orchestrator.clients.database import create_inbox_message

    if (row["id"], until) in told:
        return
    told.add((row["id"], until))
    await asyncio.to_thread(
        create_inbox_message,
        row["id"],
        row["caller"],
        f"L'agent {row['id']} s'est arrêté : forfait épuisé. Son travail est dans "
        f"{row['directory']}. Confie la suite à un nouvel agent avec ce working_directory, "
        "sans use_worktree, et ne ferme l'ancien qu'à la fin.",
    )


async def _look(row):
    from cli_agent_orchestrator.models.terminal import TerminalStatus
    from cli_agent_orchestrator.services.personal_chefs import PREFIX
    from cli_agent_orchestrator.services.status_monitor import status_monitor
    from cli_agent_orchestrator.services.terminal_service import send_input

    if await asyncio.to_thread(status_monitor.get_status, row["id"]) == TerminalStatus.PROCESSING:
        return
    name = row["seat"]
    if row["provider"] == "codex":
        if (row["id"], 0) not in told and await asyncio.to_thread(_codex_stopped, row):
            resting[name] = time.time() + REST
            if row["caller"]:
                await _tell_manager(row, 0)
        return
    manager = (row["profile"] or "").startswith(PREFIX)
    until = await asyncio.to_thread(limit_reached, name, row["conversation"])
    if until:
        resting[name] = max(resting.get(name, 0), until)
        if row["caller"]:
            await _tell_manager(row, until)
        elif until <= time.time():
            await asyncio.to_thread(
                send_input, row["id"], CONTINUE, orchestration_type=OrchestrationType.SEND_MESSAGE
            )
        elif manager:
            try:
                seat = await asyncio.to_thread(choose, "claude_code")
            except ValueError:
                return  # Everything is exhausted: this plan resumes when it resets.
            await _move(row, seat)
    elif manager and name.startswith(API):
        # Back to a subscription as soon as one is available again.
        seat = await asyncio.to_thread(choose, "claude_code", True)
        if seat:
            await _move(row, seat)


async def watch():
    while True:
        await asyncio.sleep(PERIOD)
        if not enabled():
            continue
        try:
            rows = await asyncio.to_thread(terminals)
        except Exception:
            logger.exception("Could not list the terminals")
            continue
        for row in rows:
            try:
                await _look(row)
            except Exception:
                logger.exception("Could not check the account of terminal %s", row["id"])
