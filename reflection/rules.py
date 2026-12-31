"""Code-enforced limits on what the coach may change.

The coach is asked to respect the limits; these rules make sure it does.
"""

import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from meeting.config import MeetingConfig, RoleKind, RolesConfig, deletable_roles
from meeting.prompts import LIST_REVIEW_KEY, prompt_file
from reflection.records import Lesson, LessonPlan
from reflection.schemas import LessonOp, ProposalIn, ProposalKind, SymbolLessonOp

RULES_HEADER = "Rules for every role:"
_ROLE_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")
MAX_LESSONS_PER_SYMBOL = 3


def plan_symbol_lessons(
    current: Sequence[Lesson],
    ops: Sequence[SymbolLessonOp],
    *,
    max_chars: int,
) -> LessonPlan:
    """Lessons on one stock go through the role rules, with the symbol as the
    owner and a cap of ``MAX_LESSONS_PER_SYMBOL``; new ones land in
    ``symbol_add``."""
    plan = LessonPlan()
    valid: list[LessonOp] = []
    for op in ops:
        symbol = op.symbol.strip().upper()
        if not _SYMBOL.match(symbol):
            plan.notes.append(f"dropped {op.action} for {op.symbol}: not a symbol")
            continue
        valid.append(
            LessonOp(
                action=op.action,
                role_id=symbol,
                lesson_id=op.lesson_id,
                text=op.text,
            )
        )
    owned = [
        replace(lesson, role_id=lesson.symbol or "")
        for lesson in current
        if lesson.symbol
    ]
    inner = plan_lessons(
        owned,
        valid,
        known_roles=frozenset(op.role_id for op in valid),
        coach="",
        max_per_role=MAX_LESSONS_PER_SYMBOL,
        max_chars=max_chars,
    )
    return LessonPlan(
        symbol_add=inner.add,
        replace=inner.replace,
        remove=inner.remove,
        confirm=inner.confirm,
        notes=[*plan.notes, *inner.notes],
    )


def plan_lessons(
    current: Sequence[Lesson],
    ops: Sequence[LessonOp],
    *,
    known_roles: frozenset[str],
    coach: str,
    max_per_role: int,
    max_chars: int,
    samples: Mapping[str, int] | None = None,
    min_sample: int = 0,
) -> LessonPlan:
    """The operations that fit the limits, applied in order.

    An add or replace whose basis is ``outcome`` needs ``min_sample`` scored
    calls by the role (``samples``); a ``process`` lesson needs none."""
    plan = LessonPlan()
    owner = {lesson.lesson_id: lesson.role_id for lesson in current}
    count: dict[str, int] = {}
    for lesson in current:
        count[lesson.role_id] = count.get(lesson.role_id, 0) + 1
    gone: set[int] = set()
    for op in ops:
        if op.role_id == coach or op.role_id not in known_roles:
            plan.notes.append(
                f"dropped {op.action} for {op.role_id}: not a role it may teach"
            )
            continue
        if op.action in ("add", "replace") and op.basis == "outcome":
            have = (samples or {}).get(op.role_id, 0)
            if have < min_sample:
                plan.notes.append(
                    f"dropped {op.action} for {op.role_id}: an outcome lesson needs "
                    f"{min_sample} scored calls, it has {have}"
                )
                continue
        if op.action == "add":
            text = _text(op, max_chars, plan)
            if text is None:
                continue
            if count.get(op.role_id, 0) >= max_per_role:
                plan.notes.append(
                    f"dropped a new lesson for {op.role_id}: over the limit of "
                    f"{max_per_role}; replace one instead"
                )
                continue
            plan.add.append((op.role_id, text))
            count[op.role_id] = count.get(op.role_id, 0) + 1
            continue
        if (
            op.lesson_id is None
            or owner.get(op.lesson_id) != op.role_id
            or op.lesson_id in gone
        ):
            plan.notes.append(
                f"dropped {op.action} of lesson {op.lesson_id}: not an active "
                f"lesson of {op.role_id}"
            )
            continue
        if op.action == "replace":
            text = _text(op, max_chars, plan)
            if text is None:
                continue
            plan.replace.append((op.lesson_id, text))
            gone.add(op.lesson_id)
        elif op.action == "remove":
            plan.remove.append(op.lesson_id)
            gone.add(op.lesson_id)
            count[op.role_id] -= 1
        else:
            plan.confirm.append(op.lesson_id)
    return plan


def _text(op: LessonOp, max_chars: int, plan: LessonPlan) -> str | None:
    text = " ".join((op.text or "").split())
    if not text:
        plan.notes.append(f"dropped {op.action} for {op.role_id}: no text")
        return None
    if len(text) > max_chars:
        plan.notes.append(f"cut a lesson for {op.role_id} to {max_chars} characters")
        text = text[:max_chars]
    return text


def expired(
    current: Sequence[Lesson],
    confirmed: Collection[int],
    *,
    now: datetime,
    ttl_days: int,
) -> list[int]:
    """Lessons not confirmed within ``ttl_days`` and not confirmed now."""
    limit = now - timedelta(days=ttl_days)
    return [
        lesson.lesson_id
        for lesson in current
        if lesson.confirmed_at < limit and lesson.lesson_id not in confirmed
    ]


def rule_block(prompt: str) -> str | None:
    """The shared rules: from their header line up to the next blank line."""
    lines = prompt.splitlines()
    for start, line in enumerate(lines):
        if line.strip() == RULES_HEADER:
            end = start + 1
            while end < len(lines) and lines[end].strip():
                end += 1
            return "\n".join(lines[start:end])
    return None


def current_prompt(project_root: Path, roles: RolesConfig, role_id: str) -> str | None:
    """The prompt file a rewrite would replace (a local copy first)."""
    if role_id not in roles.ids():
        return None
    path = prompt_file(project_root, role_id, roles.get(role_id).prompt)
    if path is None or not path.is_file():
        return None
    return path.read_text(encoding="utf-8")


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def target_fingerprint(
    kind: ProposalKind, role_id: str, roles: RolesConfig, current_prompt: str | None
) -> str:
    """What a proposal was written against; a change makes it out of date."""
    if kind == "prompt":
        return fingerprint(current_prompt or "")
    if kind == "add_role":
        return fingerprint(",".join(sorted(roles.ids())))
    if role_id not in roles.ids():
        return fingerprint("")
    return fingerprint(roles.get(role_id).model_dump_json())


def check_proposal(
    p: ProposalIn,
    *,
    roles: RolesConfig,
    meeting: MeetingConfig,
    priced_models: Collection[str],
    current_prompt: str | None,
    growth_limit: float,
) -> str | None:
    """None when the proposal may be offered to the user, else why not."""
    coach = meeting.reflection.coach
    if p.role_id == coach:
        return "the coach may not change itself"
    if p.kind == "add_role":
        return _check_new_role(
            p, roles, coach, priced_models, current_prompt or "", growth_limit
        )
    if p.role_id not in roles.ids():
        return f"no role {p.role_id}"
    role = roles.get(p.role_id)
    if role.kind is not RoleKind.LLM:
        return f"{p.role_id} is code, not an LLM role"
    if p.kind == "model":
        if not p.model or p.model not in priced_models:
            return f"model {p.model} has no price in pricing.yaml"
        if p.model == role.model:
            return f"{p.role_id} already uses {p.model}"
        return None
    if p.kind == "remove_role":
        if p.role_id not in deletable_roles(meeting, roles):
            return f"{p.role_id} cannot be removed: only analysts outside the core can"
        return None
    return _check_rewrite(p.prompt_text or "", current_prompt or "", growth_limit)


def _check_new_role(
    p: ProposalIn,
    roles: RolesConfig,
    coach: str,
    priced_models: Collection[str],
    template: str,
    growth_limit: float,
) -> str | None:
    """``template`` is the analyst template: a new prompt keeps its rules and
    stays about its length."""
    if not _ROLE_ID.match(p.role_id):
        return f"{p.role_id} is not a valid id (lowercase letters, digits, _)"
    if p.role_id in roles.ids() or p.role_id in (LIST_REVIEW_KEY, coach):
        return f"{p.role_id} is already taken"
    if not (p.display_name or "").strip():
        return "a new role needs a display name"
    if not p.model or p.model not in priced_models:
        return f"model {p.model} has no price in pricing.yaml"
    if not (p.prompt_text or "").strip():
        return "a new role needs a prompt"
    return _check_rewrite(p.prompt_text or "", template, growth_limit)


def _check_rewrite(new: str, current: str, growth_limit: float) -> str | None:
    if not new.strip():
        return "the new prompt is empty"
    limit = len(current) * (1 + growth_limit)
    if len(new) > limit:
        return (
            f"the new prompt is too long: {len(new)} characters, at most "
            f"{int(limit)} allowed"
        )
    block = rule_block(current)
    if block is not None and block not in new:
        return f'the new prompt drops the "{RULES_HEADER}" block'
    return None
