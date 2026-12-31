"""The manager's checkpoints: just before a stage with bench roles, the manager
sees the material so far and calls bench roles in.

Only the manager calls anyone in. A failed checkpoint falls back to the last
review's suggestion (or core and pins only) and the meeting goes on.
"""

import logging
from typing import Any

from meeting.attendance_rules import BENCH_LINE, Invitation, bench, resolve
from meeting.config import (
    GROUP_STAGES,
    AttendanceConfig,
    MeetingKindConfig,
    StageConfig,
    StageKind,
)
from meeting.context import MeetingContext
from meeting.events import EventType
from meeting.llm import LlmRequest
from meeting.prompts import prompt_file, role_system_prompt
from meeting.stages import (
    MeetingState,
    ask_structured,
    briefing,
    current_symbol,
)
from meeting.time_context import time_context

logger = logging.getLogger(__name__)


def checkpoint_timeout(kind: MeetingKindConfig, attendance: AttendanceConfig) -> int:
    """A checkpoint never waits longer than ``attendance.checkpoint_timeout_s``,
    whatever llm_timeout_s says: a lite meeting has 300 s for everything, and a
    short answer needs far less."""
    return min(kind.llm_timeout_s, attendance.checkpoint_timeout_s)


_PURPOSE = {
    StageKind.ANALYSTS: "the analyst reports",
    StageKind.DEBATE: "the bull and bear debate",
    StageKind.RISK_DEBATE: "the risk debate on the trader's plan",
}


def manager_id(ctx: MeetingContext) -> str:
    """The role that chairs this kind of meeting (runs manager_open)."""
    for stage in ctx.kind_config.stages:
        if stage.kind is StageKind.MANAGER_OPEN:
            return stage.roles[0]
    return "manager"


def role_brief(ctx: MeetingContext, role_id: str) -> str:
    """``id (name): description``, or the first paragraph of its prompt."""
    role = ctx.roles.get(role_id)
    text = role.description
    if not text:
        path = prompt_file(ctx.project_root, role_id, role.prompt)
        if path is not None and path.is_file():
            text = path.read_text(encoding="utf-8").strip().split("\n\n")[0]
    return f"{role_id} ({role.display_name}): {' '.join(text.split())}"


async def _material(
    ctx: MeetingContext, stage: StageConfig, work: dict[str, Any], symbol: str
) -> list[str]:
    if stage.kind is StageKind.ANALYSTS:
        return [await briefing(ctx, symbol)]
    reports = [f"{role}: {text}" for role, text in work.get("reports", {}).items()]
    if stage.kind is StageKind.DEBATE:
        return ["Analyst reports:", *reports] if reports else ["No analyst reports."]
    return [
        f"Research summary: {work.get('summary') or 'none'}",
        f"Trader decision: {work.get('trader')}",
    ]


async def call_in(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> tuple[str, ...]:
    """The roles attending ``stage`` for the current symbol."""
    symbol = current_symbol(state)
    key = ctx.key("invite")
    earlier = await ctx.store.event_by_key(ctx.meeting_id, key)
    if earlier is not None:
        return tuple(earlier.content["attending"])
    attendance = ctx.attendance
    on_bench = bench(stage, attendance.core)
    pins = await ctx.store.attendance_pins(ctx.kind)
    review = await ctx.store.latest_attendance_review(ctx.kind)
    suggested: list[str] = list(review.review.get("next_invites", [])) if review else []
    chair = manager_id(ctx)
    lines = [
        f"Checkpoint for {symbol}: who should join {_PURPOSE[stage.kind]}?",
        "Core roles attending: "
        + ", ".join(r for r in stage.roles if r in attendance.core),
        f"{BENCH_LINE}{', '.join(on_bench)}",
        *[role_brief(ctx, role) for role in on_bench],
        "Pinned by the user (they attend anyway): "
        + (", ".join(r for r in on_bench if r in pins) or "none"),
    ]
    if stage.kind in GROUP_STAGES:
        lines.append("This is a debate: call in the whole group or nobody.")
    else:
        lines.append(
            f"Call in at most {attendance.max_analyst_invites} bench analysts."
        )
    if review is not None:
        lines.append(
            f"Your last review suggested: {', '.join(suggested) or 'nobody'}"
            f" ({review.review.get('reason') or 'no reason given'})."
        )
    lines.append(
        "If the briefing says the symbol was picked for news or earnings, call in "
        "the analysts who cover that: a technical report cannot judge it."
    )
    lines.append(
        "A single stock with no position always needs the news and fundamentals "
        "analysts: fundamentals supplies the next earnings date, and nobody should "
        "enter before it is known. Skip them only for an ETF, or when the briefing "
        "already shows both."
    )
    lines.append(
        "Only call in roles whose view would change the decision. "
        "Answer with the ids to invite and one sentence why."
    )
    work = state["work"].get(symbol, {})
    request = LlmRequest(
        role_id=chair,
        model=attendance.dispatch_model or ctx.roles.get(chair).model or "",
        system=await role_system_prompt(ctx, chair),
        messages=[
            *await _material(ctx, stage, work, symbol),
            time_context(ctx.clock, ctx.calendar),
            "\n".join(lines),
        ],
        symbol=symbol,
    )
    fallback = False
    recovered, _ = await ask_structured(
        ctx,
        chair,
        request,
        Invitation,
        timeout_s=checkpoint_timeout(ctx.kind_config, ctx.attendance),
        retry=False,
    )
    answer = recovered.value
    if answer is None:
        error = recovered.error
        logger.warning("checkpoint before %s failed: %s", stage.kind, error)
        fallback = True
        answer = Invitation(
            invite=suggested,
            reason=f"checkpoint failed ({type(error).__name__}); "
            + ("using the last review" if review else "core roles only"),
        )
    resolved = resolve(stage, attendance, answer.invite, pins)
    await ctx.events.append(
        ctx.meeting_id,
        chair,
        EventType.INVITATION,
        {
            "stage": stage.kind.value,
            "attending": list(resolved.attending),
            "invited": list(resolved.invited),
            "pinned": [r for r in on_bench if r in pins],
            "ignored": list(resolved.ignored),
            "capped": list(resolved.capped),
            "reason": answer.reason,
            "fallback": fallback,
        },
        symbol=symbol,
        key=key,
    )
    return resolved.attending
