"""Projects end to end against stand-in CLIs and real Git repositories."""

import asyncio
import json
import os
import subprocess
import time
from collections import Counter

import pytest

from cli_agent_orchestrator.services import personal_agents as agents
from cli_agent_orchestrator.services import personal_projects as pp

CLI = r"""#!/usr/bin/env python3
import json, os, re, sys, time, pathlib
codex = os.path.basename(sys.argv[0]) == "codex"
home = pathlib.Path(os.environ["CODEX_HOME" if codex else "CLAUDE_CONFIG_DIR"])
if sys.argv[1:3] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True, "configDirectory": str(home), "orgId": home.name,
                      "email": home.name + "@example.org", "subscriptionType": "max"}))
    sys.exit()
assert "CAO_AUTH_LOCAL_TOKEN" not in os.environ
prompt = sys.stdin.read()
shared = home.parent.parent
def answer(value):
    with open(shared / "calls", "a") as f:
        f.write(json.dumps([home.name, kind, time.time()]) + "\n")
    if codex:
        pathlib.Path(sys.argv[sys.argv.index("-o") + 1]).write_text(json.dumps(value))
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 9, "cached_input_tokens": 4, "output_tokens": 5}}))
    else:
        print(json.dumps({"structured_output": value, "usage": {"input_tokens": 5, "output_tokens": 5}}))
    sys.exit()
kind = "plan" if prompt.startswith("Tu répartis") else "review" if prompt.startswith("Relis") else "work"
if (home / "exhausted").exists():
    print(json.dumps({"type": "error", "message": "You've hit your usage limit"}) if codex else
          json.dumps({"is_error": True, "result": "You've hit your session limit"}))
    sys.exit(1)
if kind == "plan":
    answer(json.loads((shared / "plan.json").read_text()))
if kind == "review":
    answer({"decision": "revise" if "REFUSE" in prompt else "approve", "reason": "vu"})
time.sleep(0.4)
if "BLOQUE" in prompt:
    answer({"status": "blocked", "summary": "Quel prix ?", "tests": "", "note": ""})
name, text = re.search(r"ECRIS (\S+) (.+)", prompt).groups()
path = pathlib.Path(name)
old = path.read_text() if path.exists() else ""
if "<<<<<<<" in old:
    text = "\n".join(l for l in old.splitlines() if not re.match("[<=>]{7}", l))
path.write_text(text + "\n")
answer({"status": "done", "summary": "fait", "tests": "ok", "note": "note " + name})
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    for name in ("claude", "codex"):
        (binaries / name).write_text(CLI)
        (binaries / name).chmod(0o755)
    for name in agents.SECRETS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", f"{binaries}:{os.environ['PATH']}")
    monkeypatch.setenv("CAO_AUTH_LOCAL_TOKEN", "secret")
    monkeypatch.setenv("CAO_PERSONAL_ACCOUNTS", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.org")
    monkeypatch.setattr(pp.pa, "guard", lambda: None)
    monkeypatch.setattr(pp.pa, "ROOT", tmp_path / "accounts")
    monkeypatch.setattr(agents, "BASE", tmp_path / "projects")
    monkeypatch.setattr(agents, "WORK", tmp_path / "work")
    monkeypatch.setattr(agents, "pool", agents.Pool())
    for name in ("projects", "workers", "locks"):
        monkeypatch.setattr(pp, name, {})
    real = pp.pa.identity

    def identity(account):
        if account.provider == "codex":
            return {"key": (account.alias,), "label": account.alias, "plan": ""}
        return real(account)

    monkeypatch.setattr(pp.pa, "identity", identity)
    for provider, alias in (
        ("claude_code", "one"),
        ("claude_code", "two"),
        ("codex", "three"),
        ("codex", "four"),
    ):
        pp.pa.register(pp.pa.Account(provider=provider, alias=alias))
    for name in ("api", "shop"):
        origin, clone = tmp_path / f"{name}.git", tmp_path / "code" / name
        run("git", "init", "-q", "--bare", "-b", "main", str(origin))
        run("git", "clone", "-q", str(origin), str(clone))
        (clone / "app.txt").write_text("initial\n")
        run("git", "-C", str(clone), "add", ".")
        run("git", "-C", str(clone), "commit", "-qm", "initial")
        run("git", "-C", str(clone), "push", "-q", "origin", "HEAD:main")
        run("git", "-C", str(clone), "remote", "set-head", "origin", "main")
    return tmp_path


def run(*command):
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


def task(repo, orders, after=()):
    return {"title": f"T {orders[:20]}", "repo": repo, "instructions": orders, "after": list(after)}


def converse(world, *messages, project=None):
    async def scenario():
        chosen = project or pp.create(pp.Create(name="Mon CMS", directory=str(world / "code")))
        for tasks in messages:
            (world / "plan.json").write_text(json.dumps({"reply": "ok", "tasks": tasks}))
            pp.send(chosen, "fais tout")
            await asyncio.gather(*pp.workers.values())
        return chosen

    return asyncio.run(scenario())


def calls(world):
    return [json.loads(line) for line in (world / "calls").read_text().splitlines()]


def test_twenty_tasks_share_accounts_and_two_repositories(world):
    (world / "code" / "api" / "draft.txt").write_text("travail en cours")
    head = run("git", "-C", str(world / "code" / "api"), "rev-parse", "HEAD")
    started = time.monotonic()
    project = converse(
        world, [task(("api", "shop")[n % 2], f"ECRIS f{n}.txt v{n}") for n in range(20)]
    )
    assert time.monotonic() - started < 20 * 0.4 + 20
    batch = project.batches[0]
    assert [t.detail for t in batch.tasks if t.phase != "done"] == []
    for repo, rest in (("api", 0), ("shop", 1)):
        for n in range(rest, 20, 2):
            assert (project.worktree(repo) / f"f{n}.txt").read_text() == f"v{n}\n"
    work = Counter(name for name, kind, _ in calls(world) if kind == "work")
    assert len(work) == 4 and max(work.values()) <= agents.PER_ACCOUNT
    assert all(t.account.split()[0] != t.reviewer.split()[0] for t in batch.tasks)
    assert len(calls(world)) == 41  # one plan, twenty works, twenty reviews
    # The operator's own copy is untouched and task copies are gone.
    assert run("git", "-C", str(world / "code" / "api"), "rev-parse", "HEAD") == head
    assert (world / "code" / "api" / "draft.txt").exists()
    assert [p.name for p in project.worktree("api").parent.iterdir()] == ["main"]
    assert "note f3.txt" in project.memory()


def test_refused_work_stops_after_three_passes(world):
    project = converse(
        world, [task("api", "REFUSE ECRIS a.txt x"), task("api", "ECRIS b.txt y", after=[1])]
    )
    first, second = project.batches[0].tasks
    assert (first.phase, first.passes) == ("blocked", 3)
    assert second.phase == "blocked" and "tâche 1" in second.detail
    assert Counter(kind for _, kind, _ in calls(world)) == {"plan": 1, "work": 3, "review": 3}
    assert not (project.worktree("api") / "a.txt").exists()


def test_same_lines_are_joined_by_an_extra_pass(world):
    project = converse(world, [task("api", "ECRIS app.txt un"), task("api", "ECRIS app.txt deux")])
    assert [t.phase for t in project.batches[0].tasks] == ["done", "done"]
    assert set((project.worktree("api") / "app.txt").read_text().split()) == {"un", "deux"}


def test_exhausted_plans_are_skipped(world):
    for name in ("claude_code.one", "codex.three"):
        (world / "accounts" / name / "exhausted").touch()
    project = converse(world, [task("api", f"ECRIS f{n}.txt v") for n in range(6)])
    assert {t.phase for t in project.batches[0].tasks} == {"done"}
    assert {name for name, _, _ in calls(world)} == {"claude_code.two", "codex.four"}


def test_all_plans_exhausted_stops_then_can_be_retried(world):
    for path in (world / "accounts").iterdir():
        (path / "exhausted").touch()
    project = converse(world, [task("api", "ECRIS a.txt x")])
    batch = project.batches[0]
    assert batch.phase == "stopped" and "Forfaits" in batch.detail
    for path in (world / "accounts").iterdir():
        (path / "exhausted").unlink()
    agents.pool = agents.Pool()

    async def again():
        pp.retry(project, batch)
        await asyncio.gather(*pp.workers.values())

    asyncio.run(again())
    assert batch.phase == "done" and batch.tasks[0].phase == "done"


def test_commits_work_without_a_git_identity(world, monkeypatch):
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.delenv(f"GIT_{role}_NAME")
        monkeypatch.delenv(f"GIT_{role}_EMAIL")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("CAO_GIT_EMAIL", "owner@example.org")
    project = converse(world, [task("api", "ECRIS a.txt x"), task("api", "ECRIS a.txt y")])
    assert {t.phase for t in project.batches[0].tasks} == {"done"}
    tree = str(project.worktree("api"))
    assert run("git", "-C", tree, "log", "-1", "--format=%ae") == "owner@example.org"


def test_decision_needed_is_reported(world):
    project = converse(world, [task("shop", "BLOQUE")])
    assert project.batches[0].tasks[0].detail == "Quel prix ?"


def test_push_sends_only_the_project_branch_and_next_message_restarts_from_main(world):
    project = converse(world, [task("api", "ECRIS a.txt x")])
    asyncio.run(pp.publish(project))
    origin = world / "api.git"
    assert run("git", "-C", str(origin), "show", f"{project.branch}:a.txt") == "x"
    assert list(project.pushed) == ["api"]
    # Squash-merge on the server, as GitHub does.
    clone = world / "code" / "api"
    (clone / "a.txt").write_text("x\n")
    run("git", "-C", str(clone), "add", "a.txt")
    run("git", "-C", str(clone), "commit", "-qm", "squash")
    run("git", "-C", str(clone), "push", "-q", "origin", "HEAD:main")
    converse(world, [task("api", "ECRIS b.txt y")], project=project)
    assert project.batches[1].tasks[0].phase == "done"
    log = run("git", "-C", str(project.worktree("api")), "log", "--format=%s", "origin/main..HEAD")
    assert "a.txt" not in log
    asyncio.run(pp.publish(project))
    assert run("git", "-C", str(origin), "show", f"{project.branch}:b.txt") == "y"


def test_stop_kills_agents_and_restart_reports_it(world):
    async def scenario():
        project = pp.create(pp.Create(name="X", directory=str(world / "code" / "api")))
        (world / "plan.json").write_text(
            json.dumps({"reply": "", "tasks": [task("api", "ECRIS a.txt x")]})
        )
        pp.send(project, "go")
        while not (project.batches[0].tasks and project.batches[0].tasks[0].phase == "coding"):
            await asyncio.sleep(0.02)
        pp.projects.clear()
        pp.load()
        reloaded = pp.projects[project.id].batches[0]
        assert reloaded.phase == "stopped" and "redémarrage" in reloaded.detail
        await pp.stop(project.batches[0])
        assert project.batches[0].tasks[0].phase == "stopped" and not pp.workers
        assert agents.pool.running.total() == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("bad", [[task("inconnu", "x")], [task("api", "x")] * 21])
def test_unusable_split_is_refused(world, bad):
    project = converse(world, bad)
    assert project.batches[0].phase == "stopped" and "refusé" in project.batches[0].detail


def test_folder_scan_ignores_worktrees_and_second_clones(world):
    run("git", "clone", "-q", str(world / "api.git"), str(world / "code" / "aa-copy"))
    run(
        "git",
        "-C",
        str(world / "code" / "api"),
        "worktree",
        "add",
        "-q",
        str(world / "code" / "wt"),
    )
    assert list(pp.find_repos(str(world / "code"))[1]) == ["api", "shop"]
