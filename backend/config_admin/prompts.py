"""Role prompts edited on the roles page: a local copy per key, with history.

The repo prompt stays untouched (the project will be open source); a local copy
in config/local/prompts/ wins over it, and deleting the copy restores it.
"""

import asyncio
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from backend.config_admin.yaml_io import write_atomic
from meeting.config import RoleKind, RolesConfig
from meeting.prompts import LIST_REVIEW_DEFAULT, LIST_REVIEW_KEY, LOCAL_PROMPTS
from meeting.store import MeetingStore


class PromptOut(BaseModel):
    key: str
    text: str
    is_custom: bool
    """True when a local copy replaces the repo prompt."""


def prompt_keys(roles: RolesConfig) -> dict[str, str]:
    """Editable prompt keys and their repo files: LLM roles and list review."""
    keys = {
        role.id: role.prompt
        for role in roles.roles
        if role.kind is RoleKind.LLM and role.prompt is not None
    }
    keys[LIST_REVIEW_KEY] = LIST_REVIEW_DEFAULT
    return keys


def _paths(project_root: Path, roles: RolesConfig, key: str) -> tuple[Path, Path]:
    default = prompt_keys(roles)[key]  # KeyError for unknown and code roles
    return project_root / LOCAL_PROMPTS / f"{key}.md", project_root / default


def read_prompt(project_root: Path, roles: RolesConfig, key: str) -> PromptOut:
    local, default = _paths(project_root, roles, key)
    path = local if local.is_file() else default
    return PromptOut(
        key=key, text=path.read_text(encoding="utf-8"), is_custom=local.is_file()
    )


async def save_prompt(
    project_root: Path,
    store: MeetingStore,
    roles: RolesConfig,
    key: str,
    text: str,
    at: datetime,
) -> PromptOut:
    local, _ = _paths(project_root, roles, key)
    before = local.read_text(encoding="utf-8") if local.is_file() else None
    await asyncio.to_thread(write_atomic, local, text)
    await store.record_config_version(f"prompt:{key}", before, text, [key], at)
    return read_prompt(project_root, roles, key)


async def restore_default(
    project_root: Path,
    store: MeetingStore,
    roles: RolesConfig,
    key: str,
    at: datetime,
) -> PromptOut:
    """Delete the local copy so the repo prompt is used again."""
    local, default = _paths(project_root, roles, key)
    before = local.read_text(encoding="utf-8") if local.is_file() else None
    local.unlink(missing_ok=True)
    await store.record_config_version(
        f"prompt:{key}", before, default.read_text(encoding="utf-8"), [key], at
    )
    return read_prompt(project_root, roles, key)
