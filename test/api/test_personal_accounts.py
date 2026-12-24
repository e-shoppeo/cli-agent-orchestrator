import asyncio
import base64
import json
import os
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cli_agent_orchestrator.api import main
from cli_agent_orchestrator.backends.tmux_backend import TmuxBackend
from cli_agent_orchestrator.models.terminal import Terminal
from cli_agent_orchestrator.services import personal_accounts as pa

URL = "/personal-accounts"
ACCOUNT = {"provider": "claude_code", "alias": "work"}
AUTH = {"Authorization": "Bearer test-private"}


@pytest.fixture
def private_server(tmp_path, monkeypatch):
    monkeypatch.setattr(pa, "ROOT", tmp_path / "profiles")
    monkeypatch.setenv("CAO_PERSONAL_ACCOUNTS", "1")
    monkeypatch.setenv("CAO_AUTH_LOCAL_TOKEN", "test-private")
    for key in (
        "AUTH0_DOMAIN",
        "CAO_AUTH_JWKS_URI",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


def test_disabled(client, monkeypatch):
    monkeypatch.delenv("CAO_PERSONAL_ACCOUNTS", raising=False)
    assert client.get(URL).status_code == 403


def test_private(client, private_server):
    assert client.post(URL, json=ACCOUNT).status_code in (401, 403)
    assert client.post(URL, json=ACCOUNT, headers=AUTH).status_code == 200
    contents = client.get(URL, headers=AUTH).json()
    assert len(contents) == 1 and "CLAUDE_CONFIG_DIR=" in contents[0]["login"]
    assert client.delete(URL + "/claude_code/work", headers=AUTH).status_code == 200
    assert client.get(URL, headers=AUTH).json() == []
    assert (pa.ROOT / "claude_code.work").is_dir()


@pytest.mark.parametrize("bad", [{"alias": "../test"}, {"provider": "other"}, {"token": "fake"}])
def test_bad_input(client, private_server, bad):
    assert client.post(URL, json=ACCOUNT | bad, headers=AUTH).status_code == 422


def test_no_symlink(client, private_server, tmp_path):
    pa.ROOT.mkdir(mode=0o700)
    (pa.ROOT / "claude_code.work").symlink_to(tmp_path)
    assert client.post(URL, json=ACCOUNT, headers=AUTH).status_code == 409


@pytest.mark.asyncio
async def test_parallel(private_server):
    async def launch(provider):
        profile = pa.Account(provider=provider, alias="work")
        pa.register(profile)
        with pa.selected(profile):
            await asyncio.sleep(0)
            return await asyncio.to_thread(pa.current.get)

    results = await asyncio.gather(launch("claude_code"), launch("codex"))
    assert results == [(v, str(pa.ROOT / (p + ".work"))) for p, v in pa.NAMES.items()]
    assert pa.current.get() is None


def test_launch(client, private_server, monkeypatch):
    monkeypatch.setattr(pa, "require_login", lambda spec: None)
    monkeypatch.setattr(main, "get_backend", lambda: Mock(spec=TmuxBackend))

    async def capture(**kwargs):
        assert pa.current.get() == ("CLAUDE_CONFIG_DIR", str(pa.ROOT / "claude_code.work"))
        assert ".cao-team/payments.md" in kwargs["initial_message"]
        assert kwargs.get("env_vars") is None
        return Terminal(
            id="a1b2c3d4",
            name="developer",
            provider="claude_code",
            session_name=kwargs["session_name"],
            status="idle",
        )

    monkeypatch.setattr(main.session_service, "create_session", capture)
    spec = ACCOUNT | {"directory": "/work", "topic": "payments"}
    assert client.post(URL + "/launch", json=spec, headers=AUTH).status_code == 404
    pa.register(pa.Account(**ACCOUNT))
    result = client.post(URL + "/launch", json=spec, headers=AUTH)
    assert result.status_code == 201, result.text
    assert result.json()["session_name"].startswith("cao-payments-cc-work-")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    assert client.post(URL + "/launch", json=spec, headers=AUTH).status_code == 409


def sign_in_codex(account, workspace, user):
    claims = base64.urlsafe_b64encode(json.dumps({"sub": user, "email": f"{user}@x"}).encode())
    token = "h." + claims.decode().rstrip("=") + ".s"
    (pa.home(account) / "auth.json").write_text(
        json.dumps({"tokens": {"account_id": workspace, "id_token": token}})
    )


def fake_claude(monkeypatch, owners):
    """``claude auth status`` answering for the profile named by CLAUDE_CONFIG_DIR."""

    def run(cmd, env, **_):
        path = env["CLAUDE_CONFIG_DIR"]
        owner = owners.get(path.rpartition(".")[2])
        if owner is None:
            raise subprocess.CalledProcessError(1, cmd)
        data = {"loggedIn": True, "configDirectory": path, "orgId": f"org-{owner}"}
        data |= {"email": f"{owner}@x", "subscriptionType": "max"}
        return SimpleNamespace(stdout=json.dumps(data).encode())

    monkeypatch.setattr(pa.subprocess, "run", run)


def test_each_profile_needs_its_own_subscription(client, private_server, monkeypatch):
    fake_claude(monkeypatch, {"a": "ann", "b": "bob", "c": "ann"})
    accounts = [pa.Account(provider="claude_code", alias=x) for x in "abcd"]
    for account in accounts:
        pa.register(account)
    rows = {r["alias"]: r for r in client.get(URL, headers=AUTH).json()}
    assert [rows[x]["identity"] for x in "abcd"] == ["ann@x", "bob@x", "ann@x", ""]
    assert [rows[x]["duplicate_of"] for x in "abcd"] == ["", "", "a", ""]
    for account, message in zip(accounts, ["même abonnement", None, "même abonnement", "sign in"]):
        with pa.selected(account):
            if message is None:
                pa.require_login(account)
            else:
                with pytest.raises(pa.HTTPException, match=message):
                    pa.require_login(account)


def test_codex_duplicate(private_server, monkeypatch):
    monkeypatch.setattr(pa.subprocess, "run", Mock())
    accounts = [pa.Account(provider="codex", alias=x) for x in "abc"]
    for account, user in zip(accounts, ("u1", "u2", "u1")):
        pa.register(account)
        sign_in_codex(account, "shared-workspace", user)
    assert [r["duplicate_of"] for r in pa.overview()] == ["", "", "a"]


def test_new_claude_profile_skips_first_run_screen(private_server):
    account = pa.Account(provider="claude_code", alias="work")
    pa.register(account)
    state = pa.home(account) / ".claude.json"
    assert json.loads(state.read_text())["hasCompletedOnboarding"] is True
    state.write_text('{"mine": 1}')
    pa.register(account)
    assert json.loads(state.read_text()) == {"mine": 1}


@pytest.mark.parametrize("inside", [True, False])
def test_claude_launch_line_keeps_only_a_profile_directory(tmp_path, monkeypatch, inside):
    """Run the real shell prefix: the account directory survives, a leaked one does not."""
    from cli_agent_orchestrator.providers.claude_code import ClaudeCodeProvider

    root = tmp_path / "it's a.dir" / "personal-accounts"
    monkeypatch.setattr(pa, "ROOT", root)
    value = str(root / "claude_code.a") if inside else str(tmp_path / "other")
    prefix = ClaudeCodeProvider("t1", "s", "w")._build_claude_command(None).rpartition("; ")[0]
    out = subprocess.run(
        ["bash", "-c", prefix + '; echo "${CLAUDE_CONFIG_DIR-gone} ${CLAUDECODE-gone}"'],
        env={"PATH": os.environ["PATH"], "CLAUDE_CONFIG_DIR": value, "CLAUDECODE": "1"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert out == f"{value if inside else 'gone'} gone"


def test_login_check(private_server, monkeypatch):
    account = pa.Account(provider="codex", alias="work")
    pa.register(account)
    sign_in_codex(account, "acct", "user")
    run = Mock()
    monkeypatch.setattr(pa.subprocess, "run", run)
    with pa.selected(account):
        pa.require_login(account)
        assert run.call_args.kwargs["env"]["CODEX_HOME"] == str(pa.home(account))
        run.side_effect = FileNotFoundError()
        with pytest.raises(pa.HTTPException, match="Check CLI"):
            pa.require_login(account)
        (pa.home(account) / "cao_personal.config.toml").unlink()
        with pytest.raises(pa.HTTPException, match="workspace-write"):
            pa.require_login(account)
