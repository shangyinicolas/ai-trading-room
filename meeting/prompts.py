"""Role prompts and skills, read from files."""

import asyncio
from collections.abc import Sequence
from pathlib import Path

from meeting.config import RolesConfig
from meeting.context import MeetingContext

LOCAL_PROMPTS = Path("config/local/prompts")
"""Prompts edited on the roles page; git-ignored, they win over the repo files."""
LIST_REVIEW_KEY = "list_review"
LIST_REVIEW_DEFAULT = "prompts/list_review.md"
ANALYST_TEMPLATE = "prompts/analyst_template.md"
"""The repo prompt of analysts added later, by the user or the coach."""
_LIST_REVIEW_CACHE = ":list_review"
"""Cache key; cannot clash with a role id (ids start with a letter)."""


def prompt_file(project_root: Path, key: str, default: str | None) -> Path | None:
    """The local ``<key>.md`` if it exists, else the default path, else None."""
    local = project_root / LOCAL_PROMPTS / f"{key}.md"
    if local.is_file():
        return local
    return None if default is None else project_root / default


LESSONS_HEADING = "## Lessons from past reviews"
LESSONS_INTRO = (
    "These come from earlier reviews of your work; they are experience, not new rules."
)


def read_role_prompt(
    project_root: Path, roles: RolesConfig, role_id: str, lessons: Sequence[str] = ()
) -> str:
    """The role's prompt (a local copy first), its skills and its lessons."""
    role = roles.get(role_id)
    parts: list[str] = []
    path = prompt_file(project_root, role_id, role.prompt)
    if path is not None:
        parts.append(path.read_text(encoding="utf-8"))
    for skill in role.skills:
        path = project_root / "skills" / f"{skill}.md"
        parts.append(path.read_text(encoding="utf-8"))
    if lessons:
        numbered = "\n".join(f"{i}. {text}" for i, text in enumerate(lessons, 1))
        parts.append(f"{LESSONS_HEADING}\n{LESSONS_INTRO}\n{numbered}")
    return "\n\n".join(parts)


def _read_prompt(ctx: MeetingContext, role_id: str) -> str:
    return read_role_prompt(
        ctx.project_root, ctx.roles, role_id, ctx.lessons.get(role_id, ())
    )


async def role_system_prompt(ctx: MeetingContext, role_id: str) -> str:
    """The role's prompt (a local copy first) and its skill files, cached per
    meeting."""
    cached = ctx.prompt_cache.get(role_id)
    if cached is None:
        cached = await asyncio.to_thread(_read_prompt, ctx, role_id)
        ctx.prompt_cache[role_id] = cached
    return cached


async def list_review_prompt(ctx: MeetingContext) -> str:
    """The list review prompt (a local copy first), cached per meeting."""
    cached = ctx.prompt_cache.get(_LIST_REVIEW_CACHE)
    if cached is None:
        path = prompt_file(ctx.project_root, LIST_REVIEW_KEY, LIST_REVIEW_DEFAULT)
        assert path is not None
        cached = await asyncio.to_thread(path.read_text, encoding="utf-8")
        ctx.prompt_cache[_LIST_REVIEW_CACHE] = cached
    return cached


async def warm_prompts(ctx: MeetingContext) -> None:
    """Read every prompt this meeting can use now, so a prompt edited on the
    roles page mid-meeting only reaches the next meeting; the same
    holds for lessons."""
    lessons: dict[str, list[str]] = {}
    for lesson in await ctx.store.active_lessons():
        lessons.setdefault(lesson.role_id, []).append(lesson.text)
    ctx.lessons = {role_id: tuple(texts) for role_id, texts in lessons.items()}
    ctx.symbol_lessons = await ctx.store.active_symbol_lessons()
    role_ids = {role_id for stage in ctx.kind_config.stages for role_id in stage.roles}
    for role_id in sorted(role_ids):
        role = ctx.roles.get(role_id)
        if role.prompt is not None:
            await role_system_prompt(ctx, role_id)
    await list_review_prompt(ctx)
