"""Opt-in subscription-to-API handoff. No credential fields in HTTP."""

import asyncio
import json
import os
import re
import shlex
import signal
import stat
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from cli_agent_orchestrator.services import personal_accounts as pa

SLOT = re.compile(r"api-[1-9][0-9]?")
ROOT = pa.CAO_HOME_DIR / "personal-api"
OBSERVER = Path(__file__).with_name("personal_usage.py")


class CreditStop(Exception):
    pass


def profile(alias):
    return pa.home(pa.Account(provider="claude_code", alias=alias))


def enable_meter(alias):
    home = profile(alias)
    target = home / "settings.json"
    if target.is_symlink():
        raise CreditStop("Configuration Claude non standard.")
    command = shlex.join([sys.executable, str(OBSERVER), str(home)])
    data = json.loads(target.read_text()) if target.exists() else {}
    if not isinstance(data, dict):
        raise CreditStop("Configuration Claude non standard.")
    entry = {"type": "command", "command": command}
    if "statusLine" in data and data["statusLine"] != entry:
        raise CreditStop("Barre de statut existante conservée. Voir la documentation.")
    data["statusLine"] = entry
    import tempfile

    with tempfile.NamedTemporaryFile(mode="w", dir=home, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, target)


def exhausted(alias):
    try:
        record = json.loads((profile(alias) / ".cao-quota.json").read_text())
        now = time.time()
        return 0 <= now - record["at"] <= 3600 * 24 * 7 and any(
            item.get("used_percentage") == 100
            and now < item["resets_at"] <= record["at"] + 7 * 86400
            for item in record["limits"]
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def safe_slot(name):
    if not SLOT.fullmatch(name):
        return False
    try:
        for path, kind in [(ROOT, stat.S_ISDIR), (ROOT / name, stat.S_ISREG)]:
            info = path.lstat()
            if info.st_uid != os.getuid() or not kind(info.st_mode) or info.st_mode & 0o077:
                return False
        return 0 < info.st_size <= 4096
    except OSError:
        return False


def slots():
    """The configured keys, in the order they are spent."""
    names = [p.name for p in ROOT.iterdir()] if ROOT.is_dir() else []
    return sorted(filter(safe_slot, names), key=lambda name: int(name[4:]))


def settings():
    pa.guard()
    return {
        "slots": slots(),
        "directory": str(ROOT),
        "claude": [
            {"alias": a["alias"], "exhausted": exhausted(a["alias"])}
            for a in pa.registered()
            if a["provider"] == "claude_code"
        ],
    }


async def invoke(spec, prompt, slot):
    if not safe_slot(slot):
        raise CreditStop("Connecteur API absent ou permissions incorrectes.")
    with TemporaryDirectory() as home:
        env = {
            "PATH": os.environ["PATH"],
            "HOME": home,
            "CLAUDE_CONFIG_DIR": home,
            "ANTHROPIC_API_KEY": (ROOT / slot).read_text().strip(),
        }
        if not env["ANTHROPIC_API_KEY"]:
            raise CreditStop("Clé vide.")
        proc = await asyncio.create_subprocess_exec(
            "claude",
            "-p",
            "--bare",
            "--model",
            "sonnet",
            "--output-format",
            "json",
            "--no-session-persistence",
            "--max-budget-usd",
            str(spec.budget),
            "--permission-mode",
            "acceptEdits",
            "--tools",
            "Read,Edit,Write,Glob,Grep",
            cwd=spec.directory,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(prompt.encode()), 1200)
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await proc.wait()
        result = json.loads(stdout)
        if not isinstance(result, dict):
            raise CreditStop("Réponse API inattendue.")
        if (
            proc.returncode == 0
            and result.get("is_error") is False
            and result.get("subtype") == "success"
        ):
            return "success"
        # Never change connectors on a rate limit, generic failure or partial work.
        reason = str(result.get("result", "")).strip().lower()
        if (
            result.get("is_error") is True
            and result.get("total_cost_usd") == 0
            and reason
            in (
                "credit balance is too low to access the anthropic api. please go to plans & billing to upgrade or purchase credits.",
                "credit balance is too low",
                "credit balance is too low.",
                "credit balance too low",
                "api error: credit balance is too low",
                "api error: credit balance too low",
            )
        ):
            return "empty"
        raise CreditStop("Arrêt API. Vérifiez le solde, le budget et le dépôt. Aucun autre essai.")


async def fallback(run, prompt):
    spec = run.spec
    run.phase = "api"
    for slot in spec.connectors:
        run.check()
        if not all(exhausted(a) for a in spec.claudes):
            raise CreditStop("Les quotas de tous les comptes ne sont plus confirmés épuisés.")
        run.connector = slot
        status = await invoke(
            spec,
            prompt
            + "\nAPI mode: edit only, no shell or staging. The supervisor stages tracked edits. Report new files.",
            slot,
        )
        run.check()
        if status == "success":
            return
        if status != "empty":
            break
    raise CreditStop("Aucun crédit API disponible. Cycle arrêté.")


def provision(slot):
    """Local only. No raw key in browser, shell arguments, history, or HTTP logs."""
    import getpass
    import tempfile
    import warnings

    if not SLOT.fullmatch(slot) or not sys.stdin.isatty():
        raise SystemExit("Use an interactive terminal and api-1, api-2, api-3, etc.")
    pa.private(ROOT, True)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(f"Anthropic {slot} (hidden): ").strip()
    if not value.startswith("sk-ant-") or len(value) > 4096 or any(c.isspace() for c in value):
        raise SystemExit("Invalid key format.")
    with tempfile.NamedTemporaryFile(mode="w", dir=ROOT, delete=False) as f:
        f.write(value)
    os.replace(f.name, ROOT / slot)


if __name__ == "__main__":
    provision(sys.argv[1] if len(sys.argv) == 2 else "")
