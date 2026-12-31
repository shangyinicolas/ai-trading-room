"""Who attends a stage: core roles, the user's pins and the manager's invites.

Pure rules, so the meeting code and the fake LLM can share them
without importing the stages.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from meeting.config import GROUP_STAGES, AttendanceConfig, StageConfig, StageKind
from meeting.llm import LlmRequest

BENCH_LINE = "Bench ids: "
"""Prefix of the line listing the roles the manager may call in."""


class Invitation(BaseModel):
    """The manager's answer at a checkpoint."""

    invite: list[str] = []
    """Bench role ids to call in; a debate role brings its whole group."""
    reason: str = ""
    """One sentence on why, shown in the meeting room."""


class AttendanceReview(BaseModel):
    """The manager's structured close."""

    summary: str
    """The closing summary spoken to the meeting."""
    useful: list[str] = []
    not_needed: list[str] = []
    next_invites: list[str] = []
    """Bench roles suggested for the next meeting of this kind."""
    reason: str = ""
    next_steps: list[str] = []
    """Follow-ups that were actually discussed in this meeting, one short line
    each (at most 4 are kept); empty when none were. The push shows them as the
    manager's own words, so they are never filled with ideas nobody raised."""


@dataclass(frozen=True)
class Resolved:
    attending: tuple[str, ...]
    """Roles that take part, in stage order."""
    invited: tuple[str, ...]
    """Bench roles the manager called in (after the rules)."""
    ignored: tuple[str, ...]
    """Names that were not on this stage's bench, core roles included (they
    attend anyway)."""
    capped: tuple[str, ...]
    """Analysts left out because of max_analyst_invites."""


def bench(stage: StageConfig, core: Collection[str]) -> tuple[str, ...]:
    """The stage's roles that are not core, in stage order."""
    return tuple(role for role in stage.roles if role not in core)


def resolve(
    stage: StageConfig,
    attendance: AttendanceConfig,
    answer: Sequence[str],
    pins: Collection[str],
) -> Resolved:
    core = set(attendance.core)
    on_bench = bench(stage, core)
    valid: list[str] = []
    ignored: list[str] = []
    for name in dict.fromkeys(answer):
        if name in on_bench:
            valid.append(name)
        else:
            ignored.append(name)
    pinned = {role for role in on_bench if role in pins}
    capped: list[str] = []
    if stage.kind in GROUP_STAGES:
        invited = list(on_bench) if valid or pinned else []
        chosen = set(invited)
    else:
        invited = []
        for name in valid:
            if name in pinned:
                continue
            if stage.kind is StageKind.ANALYSTS and (
                len(invited) >= attendance.max_analyst_invites
            ):
                capped.append(name)
            else:
                invited.append(name)
        chosen = pinned | set(invited)
    attending = tuple(r for r in stage.roles if r in core or r in chosen)
    return Resolved(
        attending=attending,
        invited=tuple(r for r in on_bench if r in invited),
        ignored=tuple(ignored),
        capped=tuple(capped),
    )


def invite_everyone(request: LlmRequest) -> Invitation:
    """The fake LLM's default answer: call in the whole bench."""
    for message in request.messages:
        for line in message.splitlines():
            if line.startswith(BENCH_LINE):
                ids = [part.strip() for part in line[len(BENCH_LINE) :].split(",")]
                return Invitation(invite=[i for i in ids if i], reason="fake")
    return Invitation(reason="fake")
