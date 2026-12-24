"""One manager conversation per project: a ``chef`` profile, its session and its reminder."""

import re
from importlib import resources
from pathlib import Path

import yaml
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from cli_agent_orchestrator.constants import CAO_HOME_DIR, LOCAL_AGENT_STORE_DIR
from cli_agent_orchestrator.services import flow_service
from cli_agent_orchestrator.services import personal_accounts as pa
from cli_agent_orchestrator.services import session_service
from cli_agent_orchestrator.utils.atomic_file import unlocked_atomic_write

PREFIX = "chef-"
FOLDER = re.compile(r"^Dossier du projet : (/.*)$", re.M)
REMINDER = (
    "[Relance automatique] Vérifie l'état de chaque agent ouvert. Relance ceux qui sont "
    "arrêtés, traite les résultats reçus, lance les tâches en attente. Si tout est fini ou "
    "si rien n'a changé, réponds en une ligne sans rien lancer."
)


class Chef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=pa.SLUG)
    directory: str = Field(min_length=1, max_length=1024, pattern=r"^/[^\r\n]*$")


def live(profile):
    """The open conversation of this chef: (session, terminal id), or None."""
    from cli_agent_orchestrator.backends.registry import get_backend
    from cli_agent_orchestrator.clients.database import list_terminals_by_session

    session = f"cao-{profile}"
    if not get_backend().session_exists(session):
        return None
    for terminal in list_terminals_by_session(session):
        if terminal["agent_profile"] == profile:
            return session, terminal["id"]
    return None


def overview():
    flows = {flow.name: flow for flow in flow_service.list_flows()}
    result = []
    for file in sorted(LOCAL_AGENT_STORE_DIR.glob(PREFIX + "*.md")):
        folder = FOLDER.search(file.read_text())
        if not folder:
            continue
        session, terminal = live(file.stem) or ("", "")
        flow = flows.get(file.stem)
        result.append(
            {
                "name": file.stem.removeprefix(PREFIX),
                "directory": folder.group(1),
                "session": session,
                "terminal": terminal,
                "reminder": flow
                and flow.model_dump(include={"enabled", "schedule", "prompt_template"}),
            }
        )
    return result


async def open_chef(chef, registry):
    from cli_agent_orchestrator.services.terminal_service import get_terminal

    if not Path(chef.directory).is_dir():
        raise HTTPException(400, "Ce dossier n'existe pas sur le serveur.")
    profile = PREFIX + chef.name
    file = LOCAL_AGENT_STORE_DIR / f"{profile}.md"
    if not file.exists():
        template = (resources.files("cli_agent_orchestrator.agent_store") / "chef.md").read_text()
        text = template.replace("name: chef\n", f"name: {profile}\n", 1)
        LOCAL_AGENT_STORE_DIR.mkdir(parents=True, exist_ok=True)
        unlocked_atomic_write(file, f"{text.rstrip()}\n\nDossier du projet : {chef.directory}\n")
    if not any(flow.name == profile for flow in flow_service.list_flows()):
        folder = CAO_HOME_DIR / "flows"
        folder.mkdir(parents=True, exist_ok=True)
        head = {
            "name": profile,
            "schedule": "0 */2 * * *",
            "agent_profile": profile,
            "provider": "claude_code",
        }
        flow = folder / f"{profile}.flow.md"
        unlocked_atomic_write(flow, f"---\n{yaml.safe_dump(head, sort_keys=False)}---\n{REMINDER}")
        flow_service.add_flow(str(flow))
    if opened := live(profile):
        return get_terminal(opened[1])
    try:
        return await session_service.create_session(
            provider="claude_code",
            agent_profile=profile,
            session_name=f"cao-{profile}",
            working_directory=chef.directory,
            registry=registry,
            inject_memory_at_start=True,
            spawn_primitive="operator_launch",
        )
    except ValueError as e:
        raise HTTPException(409, str(e))
