"""Seats: plans first, then API keys in order; chefs keep one conversation."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from cli_agent_orchestrator.clients.tmux import TmuxClient
from cli_agent_orchestrator.models.terminal import TerminalStatus
from cli_agent_orchestrator.services import flow_service
from cli_agent_orchestrator.services import personal_accounts as pa
from cli_agent_orchestrator.services import personal_chefs as chefs
from cli_agent_orchestrator.services import personal_credits as credits
from cli_agent_orchestrator.services import personal_relay as relay


def row(provider, alias, identity="me", duplicate_of=""):
    return {
        "provider": provider,
        "alias": alias,
        "identity": identity and identity + alias,
        "duplicate_of": duplicate_of,
    }


@pytest.fixture
def seats(tmp_path, monkeypatch):
    monkeypatch.setattr(pa, "ROOT", tmp_path / "accounts")
    monkeypatch.setattr(credits, "ROOT", tmp_path / "keys")
    monkeypatch.setenv("CAO_PERSONAL_ACCOUNTS", "1")
    monkeypatch.setenv("CAO_AUTH_LOCAL_TOKEN", "test-private")
    for name in ("AUTH0_DOMAIN", "CAO_AUTH_JWKS_URI"):
        monkeypatch.delenv(name, raising=False)
    rows = [row("claude_code", "one"), row("claude_code", "two"), row("codex", "x")]
    for r in rows:
        pa.register(pa.Account(provider=r["provider"], alias=r["alias"]))
    monkeypatch.setattr(pa, "overview", lambda: rows)
    busy = []
    real = relay.terminals
    monkeypatch.setattr(relay, "terminals", lambda: busy)
    relay.forget()
    relay.resting.clear()
    relay.starting.clear()
    relay.told.clear()
    yield SimpleNamespace(rows=rows, busy=busy, terminals=real)
    relay.forget()
    relay.resting.clear()


def add_key(slot):
    pa.private(credits.ROOT, True)
    (credits.ROOT / slot).write_text("sk-ant-test")
    (credits.ROOT / slot).chmod(0o600)


def test_least_busy_plan_then_keys_in_order(seats):
    for slot in ("api-10", "api-2", "api-1"):
        add_key(slot)
    seats.busy.append({"seat": "claude_code.one"})
    order = []
    for _ in range(5):
        seat = relay.choose("claude_code")
        order.append(seat.name)
        relay.resting[seat.name] = 9e12
    assert order == ["claude_code.two", "claude_code.one", "api.api-1", "api.api-2", "api.api-10"]
    settings = json.loads((pa.ROOT / "api.api-2" / "settings.json").read_text())
    assert settings["apiKeyHelper"].endswith("keys/api-2")
    with pytest.raises(ValueError, match="dev-codex"):
        relay.choose("claude_code")
    assert relay.choose("codex").name == "codex.x"
    assert relay.choose("claude_code", only_plans=True) is None


def test_signed_out_plan_never_spends_credit(seats):
    add_key("api-1")
    seats.rows[:] = [row("claude_code", "one", identity="")]
    with pytest.raises(ValueError, match="Reconnectez"):
        relay.choose("claude_code")
    seats.rows.clear()
    relay.forget()
    assert relay.choose("codex") is None


@pytest.mark.asyncio
async def test_launch_gives_both_sessions_and_windows_the_account(seats, monkeypatch):
    saved = Mock()
    monkeypatch.setattr(relay, "_record", saved)
    environments = []

    async def create():
        client = TmuxClient.__new__(TmuxClient)
        client.server = Mock()
        environments.append({"CAO_AUTH_LOCAL_TOKEN": "kept"})
        client._apply_personal_account(environments[-1])
        return SimpleNamespace(id="t1")

    await relay.launch("claude_code", create)
    await relay.launch("kiro_cli", create)
    path = pa.ROOT / "claude_code.one"
    assert environments[0] == {"CAO_AUTH_LOCAL_TOKEN": "kept", "CLAUDE_CONFIG_DIR": str(path)}
    assert environments[1] == {"CAO_AUTH_LOCAL_TOKEN": "kept"}
    assert saved.call_count == 1 and pa.current.get() is None and not +relay.starting


def test_recorded_seat_and_conversation_are_read_back(seats, isolated_memory_db):
    from cli_agent_orchestrator.clients import database as db

    db.create_terminal("t1", "cao-s", "w", "claude_code", "chef-cms", allowed_tools=["fs_read"])
    db.create_terminal("t2", "cao-s", "w2", "claude_code", "developer")
    for conversation in ("old", "c1"):
        db.create_launch_record(
            "t1", "cao-s", "claude_code", None, None, None, None, provider_session_id=conversation
        )
    relay._record("t1", relay.choose("claude_code"))
    (found,) = seats.terminals()
    assert (found["id"], found["seat"], found["conversation"], found["tools"]) == (
        "t1",
        "claude_code.one",
        "c1",
        ["fs_read"],
    )
    relay._record("t1", relay.choose("claude_code"), conversation="c2")
    assert seats.terminals()[0]["conversation"] == "c2"


def test_reset_time():
    now = datetime(2026, 12, 24, 10, tzinfo=timezone.utc).timestamp()  # 14:00 in Dubai
    hours = lambda text: (relay.reset_time(text, now) - now) / 3600
    assert hours("You've hit your weekly limit · resets 4pm (Asia/Dubai)") == 2
    assert hours("resets 1:30pm (Asia/Dubai)") == 23.5
    assert hours("resets Jan 2, 2pm (Asia/Dubai)") == 9 * 24
    assert hours("Credit balance is too low") == 1


def conversation(*entries):
    folder = pa.ROOT / "claude_code.one" / "projects" / "-repo"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "c1.jsonl").write_text("\n".join(json.dumps(e) for e in entries))


def stop(text="You've hit your session limit · resets 4pm (Asia/Dubai)"):
    return {
        "type": "assistant",
        "isApiErrorMessage": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "message": {"content": [{"type": "text", "text": text}]},
    }


def test_only_a_final_limit_counts(seats):
    conversation(stop(), {"type": "system"})
    assert relay.limit_reached("claude_code.one", "c1")
    conversation(stop(), {"type": "user", "message": {"content": "go"}})
    assert not relay.limit_reached("claude_code.one", "c1")
    conversation(stop("API Error: overloaded"))
    assert not relay.limit_reached("claude_code.one", "c1")
    assert not relay.limit_reached("claude_code.one", "absent")


@pytest.fixture
def idle(monkeypatch):
    from cli_agent_orchestrator.services.status_monitor import status_monitor

    monkeypatch.setattr(status_monitor, "get_status", lambda _: TerminalStatus.IDLE)
    move = AsyncMock()
    monkeypatch.setattr(relay, "_move", move)
    return move


CHEF = {
    "id": "t1",
    "provider": "claude_code",
    "conversation": "c1",
    "caller": None,
    "profile": "chef-cms",
    "directory": "/srv/x",
    "seat": "claude_code.one",
}


@pytest.fixture
def sent(monkeypatch):
    sent = SimpleNamespace(inbox=Mock(), text=Mock())
    monkeypatch.setattr("cli_agent_orchestrator.clients.database.create_inbox_message", sent.inbox)
    monkeypatch.setattr("cli_agent_orchestrator.services.terminal_service.send_input", sent.text)
    return sent


@pytest.mark.asyncio
async def test_chef_changes_account_then_waits_then_leaves_credit(seats, idle, sent):
    conversation(stop())
    await relay._look(CHEF)
    assert idle.await_args.args[1].name == "claude_code.two"
    relay.resting["claude_code.two"] = 9e12
    idle.reset_mock()
    await relay._look(CHEF)
    idle.assert_not_awaited()  # nothing left: wait
    old = stop() | {"timestamp": "2026-01-01T00:00:00Z"}
    conversation(old)
    await relay._look(CHEF)
    assert sent.text.call_args.args == ("t1", relay.CONTINUE)
    await relay._look(CHEF | {"seat": "api.api-1"})
    idle.assert_not_awaited()
    relay.resting.clear()
    await relay._look(CHEF | {"seat": "api.api-1"})
    assert idle.await_args.args[1].name == "claude_code.one"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,seat", [("claude_code", "claude_code.one"), ("codex", "codex.x")]
)
async def test_stopped_worker_is_reported_once(seats, idle, sent, monkeypatch, provider, seat):
    conversation(stop())
    monkeypatch.setattr(relay, "_codex_stopped", lambda _: True)
    worker = CHEF | {"provider": provider, "seat": seat, "caller": "boss", "profile": "dev"}
    await relay._look(worker)
    await relay._look(worker)
    assert sent.inbox.call_count == 1 and sent.inbox.call_args.args[:2] == ("t1", "boss")
    assert "/srv/x" in sent.inbox.call_args.args[2]
    idle.assert_not_awaited()
    assert relay.resting[seat] > 0


@pytest.fixture
def project(tmp_path, monkeypatch):
    flows = {}
    monkeypatch.setattr(chefs, "LOCAL_AGENT_STORE_DIR", tmp_path / "store")
    monkeypatch.setattr(chefs, "CAO_HOME_DIR", tmp_path)

    def add(path):
        flow = Mock(schedule="0 */2 * * *", file_path=path, agent_profile="chef-cms", script=None)
        flow.name = "chef-cms"
        flow.model_dump.return_value = {"enabled": True}
        flows["chef-cms"] = flow

    monkeypatch.setattr(flow_service, "add_flow", add)
    monkeypatch.setattr(flow_service, "list_flows", lambda: list(flows.values()))
    monkeypatch.setattr(flow_service, "get_flow", flows.get)
    monkeypatch.setattr(flow_service, "db_update_flow_run_times", Mock())
    return tmp_path


@pytest.mark.asyncio
async def test_chef_is_created_once_then_reopened(project, monkeypatch):
    create = AsyncMock(return_value="new")
    monkeypatch.setattr(chefs.session_service, "create_session", create)
    monkeypatch.setattr(chefs, "live", lambda _: None)
    chef = chefs.Chef(name="cms", directory=str(project))
    assert await chefs.open_chef(chef, None) == "new"
    assert create.await_args.kwargs["session_name"] == "cao-chef-cms"
    profile = project / "store" / "chef-cms.md"
    from cli_agent_orchestrator.utils.agent_profiles import parse_agent_profile_text

    parsed = parse_agent_profile_text(profile.read_text(), "chef-cms")
    assert (parsed.name, parsed.model, parsed.role) == ("chef-cms", "sonnet", "supervisor")
    assert "execute_bash" not in parsed.allowedTools and "fs_write" not in parsed.allowedTools
    profile.write_text(profile.read_text() + "\nPersonnalisé")
    monkeypatch.setattr(chefs, "live", lambda _: ("cao-chef-cms", "t1"))
    monkeypatch.setattr(
        "cli_agent_orchestrator.services.terminal_service.get_terminal", lambda i: i
    )
    assert await chefs.open_chef(chef, None) == "t1"
    assert profile.read_text().endswith("Personnalisé") and create.await_count == 1
    assert chefs.overview()[0]["directory"] == str(project)


@pytest.mark.asyncio
@pytest.mark.parametrize("live,busy,sent", [(True, False, 1), (True, True, 0), (False, False, 0)])
async def test_reminder_goes_to_the_open_chef(project, monkeypatch, live, busy, sent):
    monkeypatch.setattr(chefs.session_service, "create_session", AsyncMock())
    monkeypatch.setattr(chefs, "live", lambda _: None)
    await chefs.open_chef(chefs.Chef(name="cms", directory=str(project)), None)
    monkeypatch.setattr(chefs, "live", lambda _: ("cao-chef-cms", "t1") if live else None)
    monkeypatch.setattr(flow_service, "_is_terminal_busy", lambda _: busy)
    send, create = Mock(), AsyncMock()
    monkeypatch.setattr(flow_service, "send_input", send)
    monkeypatch.setattr(flow_service, "create_terminal", create)
    assert await flow_service.execute_flow("chef-cms") is bool(sent)
    assert send.call_count == sent and not create.await_count
    if sent:
        assert send.call_args.args == ("t1", chefs.REMINDER)
