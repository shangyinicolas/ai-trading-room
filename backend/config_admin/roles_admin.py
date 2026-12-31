"""Add and delete analyst roles from the roles page.

A new role is analyst-type: it joins every meeting kind's analysts stage as a
bench role, uses the shared analyst template as its repo prompt and keeps the
user's prompt text in config/local/prompts/<id>.md. Only analyst-type roles
that are not core can be deleted; debates, decisions and execution need theirs.
roles.yaml and meeting.yaml are validated together before either is written.
"""

import asyncio
import copy
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from backend.config_admin.checks import ConfigInvalid, FieldError, validate_pair
from backend.config_admin.registry import example_path, local_path
from backend.config_admin.yaml_io import read_values, render_update, write_atomic
from backend.services import AppServices
from meeting.config import StageKind, deletable_roles
from meeting.prompts import ANALYST_TEMPLATE, LIST_REVIEW_KEY, LOCAL_PROMPTS


class NewRoleIn(BaseModel):
    id: str
    display_name: str
    description: str = ""
    model: str
    prompt_text: str
    mcp_servers: list[str] = []
    skills: list[str] = []


class RoleNotFoundError(LookupError):
    pass


def _source(config_dir: Path, name: str) -> tuple[str | None, str]:
    """(text before the change or None, text to render the change into)."""
    local = local_path(config_dir, name)
    before = local.read_text(encoding="utf-8") if local.is_file() else None
    return before, before or example_path(config_dir, name).read_text(encoding="utf-8")


async def _write(
    services: AppServices,
    root: Path,
    config_dir: Path,
    changes: list[tuple[str, dict[str, Any]]],
    summary: list[str],
) -> None:
    """Render, re-check, write in order, record and reload."""
    rendered: list[tuple[str, str | None, str]] = []
    for name, values in changes:
        before, source = _source(config_dir, name)
        rendered.append((name, before, render_update(source, values)))
    on_disk = {name: yaml.safe_load(text) or {} for name, _, text in rendered}
    validate_pair(root, config_dir, on_disk["roles"], on_disk["meeting"])
    now = services.lists.clock.now()
    for name, before, text in rendered:
        await asyncio.to_thread(write_atomic, local_path(config_dir, name), text)
        await services.store.record_config_version(name, before, text, summary, now)
    if services.live is not None:
        await services.live.reload("roles")


async def add_role(
    services: AppServices, root: Path, config_dir: Path, body: NewRoleIn
) -> None:
    roles, _ = read_values(config_dir, "roles")
    meeting, _ = read_values(config_dir, "meeting")
    role: dict[str, Any] = {
        "id": body.id,
        "display_name": body.display_name,
        "kind": "llm",
        "model": body.model,
        "prompt": ANALYST_TEMPLATE,
        "description": body.description,
    }
    if body.mcp_servers:
        role["mcp_servers"] = body.mcp_servers
    if body.skills:
        role["skills"] = body.skills
    new_roles = copy.deepcopy(roles)
    new_roles["roles"] = [*roles.get("roles", []), role]
    new_meeting = copy.deepcopy(meeting)
    for kind in new_meeting.get("meetings", {}).values():
        for stage in kind.get("stages", []):
            if stage.get("kind") == StageKind.ANALYSTS.value:
                stage["roles"] = [*stage.get("roles", []), body.id]
    if body.id == LIST_REVIEW_KEY:
        raise ConfigInvalid(
            [
                FieldError(
                    field="id",
                    message=f"{body.id} is the list review prompt's name; pick another",
                )
            ]
        )
    validate_pair(root, config_dir, new_roles, new_meeting)
    if not body.prompt_text.strip():
        raise ConfigInvalid([FieldError(field="prompt_text", message="empty prompt")])
    # roles first: a role no stage lists yet is still a valid configuration.
    await _write(
        services,
        root,
        config_dir,
        [("roles", new_roles), ("meeting", new_meeting)],
        [f"added {body.id}"],
    )
    prompt = root / LOCAL_PROMPTS / f"{body.id}.md"
    await asyncio.to_thread(write_atomic, prompt, body.prompt_text)
    await services.store.record_config_version(
        f"prompt:{body.id}",
        None,
        body.prompt_text,
        [body.id],
        services.lists.clock.now(),
    )


async def delete_role(
    services: AppServices, root: Path, config_dir: Path, role_id: str
) -> None:
    roles, _ = read_values(config_dir, "roles")
    meeting, _ = read_values(config_dir, "meeting")
    if role_id not in {r.get("id") for r in roles.get("roles", [])}:
        raise RoleNotFoundError(role_id)
    current_roles, current_meeting = validate_pair(root, config_dir, roles, meeting)
    if role_id not in deletable_roles(current_meeting, current_roles):
        raise ConfigInvalid(
            [
                FieldError(
                    field="",
                    message=f"{role_id} cannot be deleted: only analyst roles "
                    "outside the core can be",
                )
            ]
        )
    new_roles = copy.deepcopy(roles)
    new_roles["roles"] = [r for r in roles["roles"] if r.get("id") != role_id]
    new_meeting = copy.deepcopy(meeting)
    for kind in new_meeting.get("meetings", {}).values():
        for stage in kind.get("stages", []):
            stage["roles"] = [r for r in stage.get("roles", []) if r != role_id]
    # meeting first: no stage may name a role that is gone. The prompt file
    # stays, so rolling both files back restores the role as it was.
    await _write(
        services,
        root,
        config_dir,
        [("meeting", new_meeting), ("roles", new_roles)],
        [f"deleted {role_id}"],
    )
    await services.store.remove_from_pins(role_id, services.lists.clock.now())
