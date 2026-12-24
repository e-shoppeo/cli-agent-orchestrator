import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from cli_agent_orchestrator.backends import registry
from cli_agent_orchestrator.backends.tmux_backend import TmuxBackend
from cli_agent_orchestrator.services import agent_step
from cli_agent_orchestrator.services import personal_credits as cr
from cli_agent_orchestrator.services import personal_review as pr
from cli_agent_orchestrator.services import terminal_service
from cli_agent_orchestrator.services.personal_usage import record


@pytest.fixture
def spec(tmp_path, monkeypatch):
    monkeypatch.setattr(pr.pa, "ROOT", tmp_path / "profiles")
    monkeypatch.setattr(cr, "ROOT", tmp_path / "connectors")
    monkeypatch.setattr(pr.pa, "guard", lambda: None)
    monkeypatch.setattr(pr.pa, "require_login", lambda _: None)
    monkeypatch.setattr(registry, "get_backend", lambda: Mock(spec=TmuxBackend))
    monkeypatch.setattr(pr, "runs", {})
    for k in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
    ):
        monkeypatch.delenv(k, raising=False)
    for name in ("one", "two", "review"):
        pr.pa.register(
            pr.pa.Account(alias=name, provider="codex" if name == "review" else "claude_code")
        )
    root = tmp_path / "project"
    root.mkdir()
    pr.git(root, "init", "-q")
    pr.git(root, "config", "user.name", "Test")
    pr.git(root, "config", "user.email", "test@example.org")
    (root / "app.txt").write_text("initial")
    (root / "package.json").write_text('{"scripts":{"test":"node -e \\"process.exit(0)\\""}}')
    pr.git(root, "add", ".")
    pr.git(root, "commit", "-qm", "init")
    monkeypatch.setattr(terminal_service, "get_working_directory", lambda _: str(root))
    return pr.Spec(
        claudes=["one", "two"],
        codex="review",
        topic="shopify",
        tests="npm",
        task="test",
        directory=str(root),
    )


def edit(spec, value):
    (pr.Path(spec.directory) / "app.txt").write_text(value)
    pr.git(spec.directory, "add", "app.txt")


async def fake_run(spec, monkeypatch, mode):
    calls = []

    async def turn(**opts):
        p = opts["provider"]
        tid = "aaaa1111" if p == "claude_code" else "bbbb2222"
        assert opts["reuse_terminal_id"] == (tid if p in calls else None)
        opts["on_step_terminal_ready"](tid, "fingerprint")
        calls.append(p)
        key, path = pr.pa.current.get()
        assert path.endswith("claude_code.two" if p == "claude_code" else "codex.review")
        if p == "claude_code":
            edit(spec, str(len(calls)))
            msg = "done"
        else:
            assert opts["agent"] == "personal-reviewer"
            tree = pr.git(spec.directory, "write-tree")
            if mode == "tamper":
                edit(spec, "changed")
            msg = json.dumps(
                {
                    "tree": tree,
                    "reason": "checked",
                    "decision": (
                        "revise"
                        if mode == "loop" or (mode == "retry" and len(calls) == 2)
                        else "approve"
                    ),
                }
            )
            if mode == "malformed":
                msg = "yes"
        return SimpleNamespace(terminal_id=tid, last_message=msg)

    monkeypatch.setattr(agent_step, "run_agent_step", turn)
    if mode != "retry":
        monkeypatch.setattr(pr, "tests", AsyncMock(return_value=mode != "failed"))
    result = await pr.start(spec, None)
    run = pr.runs[result["id"]]
    await run.worker
    return run, calls


@pytest.mark.parametrize(
    "claudes,expected",
    [
        (["a"], "aaaa"),
        (["a", "b"], "abab"),
        (["a", "b", "c"], "abca"),
        (["a", "b", "c", "d"], "abcd"),
        (["a", "b", "c", "d", "e"], "abcd"),
    ],
)
def test_topics_spread_over_accounts(spec, claudes, expected):
    picked = [
        spec.model_copy(update={"claudes": claudes, "topic": topic}).developer
        for topic in ("payments", "shopify", "routing", "cms")
    ]
    assert "".join(picked) == expected


TREE = "a" * 40


@pytest.mark.parametrize(
    "raw,reason",
    [
        ('• {"tree":"%s","decision":"approve","reason":"ok"}', "ok"),
        ('{"tree":"%s","decision":"approve","reason":"ok"}', "ok"),
        ('• {"tree":"%s","decision":"approve","reason":"deux\n  lignes"}', "deux lignes"),
        (
            '• {"tree":"%s","decision":"approve","reason":"ok"}\n\n  Worked for 9s • 5:05 PM',
            "ok",
        ),
        (
            '• Je lis le diff.\n\n• {"tree":"%s","decision":"approve","reason":"ok"}',
            "ok",
        ),
    ],
)
def test_verdict_from_terminal(raw, reason):
    verdict = pr.parse_verdict(raw % TREE)
    assert (verdict.tree, verdict.decision, verdict.reason) == (TREE, "approve", reason)


@pytest.mark.parametrize(
    "raw",
    [
        "yes",
        '• {"tree":"x","decision":"approve","reason":"ok"}\n\n• En fait non.',
        '• Exemple {"tree":"x","decision":"approve","reason":"ok"}',
        '• {"tree":"x","decision":"maybe","reason":"ok"}',
    ],
)
def test_verdict_refused(raw):
    with pytest.raises(ValueError):
        pr.parse_verdict(raw)


@pytest.mark.asyncio
async def test_slow_hook_commits_without_seeing_the_token(spec, monkeypatch):
    monkeypatch.setattr(pr.git, "__kwdefaults__", {"timeout": 1})
    monkeypatch.setenv("CAO_AUTH_LOCAL_TOKEN", "private")
    run, _ = await fake_run(spec, monkeypatch, "ok")
    hook = pr.Path(spec.directory) / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\nsleep 2\ntest -z "$CAO_AUTH_LOCAL_TOKEN"\n')
    hook.chmod(0o755)
    assert (await pr.commit(run.id))["phase"] == "committed"


@pytest.mark.asyncio
async def test_repeated_alias_refused(spec):
    spec.claudes = ["one", "one"]
    with pytest.raises(HTTPException):
        await pr.start(spec, None)


@pytest.mark.asyncio
async def test_real_git_and_npm(spec, monkeypatch):
    run, calls = await fake_run(spec, monkeypatch, "retry")
    assert run.phase == "approved", run.detail
    assert calls == ["claude_code", "codex"] * 2
    assert pr.git(spec.directory, "rev-parse", "HEAD") == run.base
    committed = await pr.commit(run.id)
    assert committed["phase"] == "committed"
    assert pr.git(spec.directory, "rev-parse", "HEAD^{tree}") == run.tree
    with pytest.raises(HTTPException):
        await pr.commit(run.id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,count", [("tamper", 2), ("failed", 3), ("loop", 6), ("malformed", 2)]
)
async def test_refusals(spec, monkeypatch, mode, count):
    run, calls = await fake_run(spec, monkeypatch, mode)
    assert run.phase == "stopped"
    assert len(calls) == count
    with pytest.raises(HTTPException):
        await pr.commit(run.id)


@pytest.mark.asyncio
async def test_recheck(spec, monkeypatch):
    run, _ = await fake_run(spec, monkeypatch, "ok")
    edit(spec, "not reviewed")
    with pytest.raises(HTTPException):
        await pr.commit(run.id)
    assert pr.git(spec.directory, "rev-parse", "HEAD") == run.base
    with pytest.raises(HTTPException):
        await pr.start(spec, None)


def test_quota(spec):
    assert not cr.exhausted("one")
    cr.enable_meter("one")
    home = cr.profile("one")
    assert "statusLine" in json.loads((home / "settings.json").read_text())
    for percent, seconds, expected in [(99, 500, False), (100, -1, False), (100, 500, True)]:
        record(
            home,
            {
                "rate_limits": {
                    "seven_day": {"used_percentage": percent, "resets_at": time.time() + seconds}
                },
                "private": "secret",
            },
        )
        assert cr.exhausted("one") == expected
        assert "secret" not in (home / ".cao-quota.json").read_text()


@pytest.mark.asyncio
async def test_credits(spec, monkeypatch):
    spec.connectors = ["api-1", "api-2", "api-3"]
    run = pr.Run(spec, "base")
    invoke = AsyncMock(side_effect=["empty", "success"])
    monkeypatch.setattr(cr, "invoke", invoke)
    with pytest.raises(cr.CreditStop):
        await cr.fallback(run, "prompt")
    assert not invoke.called
    monkeypatch.setattr(cr, "exhausted", lambda _: True)
    await cr.fallback(run, "prompt")
    assert [c.args[2] for c in invoke.call_args_list] == ["api-1", "api-2"]
    invoke.reset_mock()
    invoke.side_effect = cr.CreditStop("429")
    with pytest.raises(cr.CreditStop):
        await cr.fallback(run, "prompt")
    assert invoke.call_count == 1


def test_private_slot(spec):
    cr.ROOT.mkdir(mode=0o700)
    path = cr.ROOT / "api-1"
    path.write_text("test-only")
    path.chmod(0o644)
    assert not cr.safe_slot("api-1")
    path.chmod(0o600)
    assert cr.safe_slot("api-1")
    (cr.ROOT / "api-2").symlink_to(path)
    assert not cr.safe_slot("api-2")
    assert "test-only" not in str(cr.settings())


def test_auth_required(client, monkeypatch):
    monkeypatch.delenv("CAO_PERSONAL_ACCOUNTS", raising=False)
    for url in ("/personal-reviews", "/personal-credits"):
        assert client.get(url).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason,amount,expected",
    [
        ("Credit balance is too low", 0, "empty"),
        ("Credit balance is too low", 0.5, "stop"),
        ("429: rate limit", 0, "stop"),
        ("unauthorized", 0, "stop"),
        ("ok", 0.01, "success"),
    ],
)
async def test_cli_response(spec, monkeypatch, reason, amount, expected):
    cr.ROOT.mkdir(mode=0o700)
    path = cr.ROOT / "api-1"
    path.write_text("test-only")
    path.chmod(0o600)
    monkeypatch.setenv("CAO_AUTH_LOCAL_TOKEN", "not-for-provider")

    async def spawn(*args, **kwargs):
        assert "test-only" not in repr(args)
        assert kwargs["env"]["ANTHROPIC_API_KEY"] == "test-only"
        assert "CAO_AUTH_LOCAL_TOKEN" not in kwargs["env"]
        assert "--bare" in args and "-p" in args and "--max-budget-usd" in args
        result = json.dumps(
            {
                "subtype": "success",
                "result": reason,
                "is_error": reason != "ok",
                "total_cost_usd": amount,
            }
        )
        return SimpleNamespace(
            returncode=int(reason != "ok"),
            communicate=AsyncMock(return_value=(result.encode(), None)),
        )

    monkeypatch.setattr(cr.asyncio, "create_subprocess_exec", spawn)
    if expected == "stop":
        with pytest.raises(cr.CreditStop):
            await cr.invoke(spec, "test", "api-1")
    else:
        assert await cr.invoke(spec, "test", "api-1") == expected


@pytest.mark.asyncio
async def test_only_one_exhausted_stays_native(spec, monkeypatch):
    spec.connectors = ["api-1"]
    monkeypatch.setattr(cr, "exhausted", lambda alias: alias == "two")
    fallback = AsyncMock()
    monkeypatch.setattr(cr, "fallback", fallback)
    turn = AsyncMock(return_value=SimpleNamespace(terminal_id="aaaa1111", last_message="ok"))
    monkeypatch.setattr(agent_step, "run_agent_step", turn)
    run = pr.Run(spec, "base")
    await run.turn(None, "claude", "test")
    assert turn.call_count == 1 and not fallback.called


@pytest.mark.asyncio
async def test_both_exhausted_uses_api(spec, monkeypatch):
    spec.connectors = ["api-1"]
    monkeypatch.setattr(cr, "exhausted", lambda alias: True)

    async def pretend(*args):
        (pr.Path(spec.directory) / "app.txt").write_text("API modification")
        return "success"

    monkeypatch.setattr(cr, "invoke", pretend)
    run = pr.Run(spec, pr.prepare(spec))
    await run.turn(None, "claude", "test")
    assert run.connector == "api-1"
    assert pr.snapshot(spec.directory, run.base)
