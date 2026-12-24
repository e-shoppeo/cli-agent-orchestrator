import asyncio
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
        assert kwargs["env_vars"] is None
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


def test_login_check(private_server, monkeypatch):
    account = pa.Account(provider="codex", alias="work")
    pa.register(account)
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
