"""The coded meeting stages.

Each stage takes the context and the graph state and returns a state update.
Roles get their context from code (account, quote, earlier stages), not from
tool calls; tool use arrives with the data MCP plan.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from typing import Any, NotRequired, TypedDict

from pydantic import BaseModel

from core.domain import Side
from mcp_servers.data.indicators import returns_pct
from mcp_servers.data.models import Bars
from meeting.attendance_rules import AttendanceReview
from meeting.breaker import ProviderPaused
from meeting.broker_gateway import BrokerGatewayError, OrderOutcome
from meeting.chart import chart_atr, record_chart
from meeting.conclusion import Absence, Switch, build_conclusion, clean_steps
from meeting.config import StageConfig, StageKind
from meeting.context import MeetingContext
from meeting.costs import cost_usd, usd_to_aud
from meeting.decisions import (
    Modification,
    TradeDecision,
    adds_risk,
    apply_modification,
    clamp_to_trader,
    hold_decision,
)
from meeting.entry_plan import entry_plan
from meeting.events import SYSTEM, EventType
from meeting.execution import PreparedOrder, prepare_order, send_order
from meeting.grounding import (
    AnalystReport,
    render,
    tool_results_text,
    verify_report,
)
from meeting.llm import LlmRequest, Usage
from meeting.own_record import own_record_line
from meeting.prompts import role_system_prompt
from meeting.recovery import (
    EmptyAnswer,
    Reason,
    Recovered,
    RetryBudget,
    classify,
    fallback_models_for,
    provider_of,
    run_with_recovery,
)
from meeting.routing_llm import MissingKeyError
from meeting.status_card import meeting_card, symbol_card
from meeting.store import QueuedOrder, QueuedOrderStatus
from meeting.strategy_board import strategy_board_line
from meeting.time_context import time_context
from meeting.toolbox import RoleTools, ToolOutcome

logger = logging.getLogger(__name__)

EXECUTION = "execution"
MANAGER = "manager"


class MeetingState(TypedDict):
    meeting_id: str
    symbols: list[str]
    symbol_index: int
    work: dict[str, dict[str, Any]]
    """Per symbol: reports, debate, summary, trader, risk, final, order, mods."""
    notes: list[str]
    """Plain user messages, shown to every later role."""
    round: NotRequired[int]
    """Which round of choosing symbols is running; 1 when absent."""


def decision_id_for(meeting_id: str, symbol: str) -> str:
    """Stable per meeting and symbol, so a resumed meeting cannot order twice."""
    return f"{meeting_id}:{symbol}"


def current_symbol(state: MeetingState) -> str:
    return state["symbols"][state["symbol_index"]]


def _work(state: MeetingState, symbol: str) -> dict[str, Any]:
    return dict(state["work"].get(symbol, {}))


def _with_work(
    state: MeetingState, symbol: str, work: dict[str, Any]
) -> dict[str, Any]:
    return {"work": {**state["work"], symbol: work}}


# --- talking to roles -------------------------------------------------------------


async def record_usage(ctx: MeetingContext, role_id: str, usage: Usage) -> None:
    try:
        usd = cost_usd(usage, ctx.pricing)
    except KeyError:
        logger.warning("no price for model %s; recording zero cost", usage.model)
        usd = Decimal(0)
    await ctx.store.record_llm_usage(
        meeting_id=ctx.meeting_id,
        role_id=role_id,
        model=usage.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cost_usd=usd,
        cost_aud=usd_to_aud(usd, ctx.pricing),
        at=ctx.clock.now(),
    )


async def _request(
    ctx: MeetingContext,
    role_id: str,
    symbol: str | None,
    messages: list[str],
    *,
    cache_prefix: bool = False,
) -> LlmRequest:
    """The time block sits just before the final instruction: it changes every
    minute, so anything after it could never be reused from the cache."""
    role = ctx.roles.get(role_id)
    *context, instruction = messages or [""]
    return LlmRequest(
        role_id=role_id,
        model=role.model or "",
        system=await role_system_prompt(ctx, role_id),
        messages=[*context, time_context(ctx.clock, ctx.calendar), instruction],
        symbol=symbol,
        # The last context block: the time block after it changes every minute.
        cache_block=len(context) - 1 if cache_prefix and context else None,
    )


async def record_tool_outcomes(
    ctx: MeetingContext,
    role_id: str,
    symbol: str | None,
    event_key: str,
    outcomes: list[ToolOutcome],
) -> None:
    """Write each tool call and its full result (the page folds them)."""
    for index, outcome in enumerate(outcomes, start=1):
        call = await ctx.events.append(
            ctx.meeting_id,
            role_id,
            EventType.TOOL_CALL,
            {
                "call_id": outcome.call_id,
                "server": outcome.server,
                "tool": outcome.tool,
                "arguments": outcome.arguments,
            },
            symbol=symbol,
            key=f"{event_key}/call{index}",
        )
        await ctx.events.append(
            ctx.meeting_id,
            role_id,
            EventType.TOOL_RESULT,
            {
                "call_id": outcome.call_id,
                "result": outcome.result,
                "is_error": outcome.is_error,
            },
            symbol=symbol,
            parent_seq=call.seq,
            key=f"{event_key}/result{index}",
        )


# Part of the role's LLM timeout that may go to fetching data; the rest is
# left for the answer. The hard timeout around tool use is a backstop only.
_TOOL_BUDGET_SHARE = 0.5
_BACKSTOP_FACTOR = 2


def _role_tools(ctx: MeetingContext, role_id: str, key: str) -> RoleTools:
    """Tools for one utterance; call ids name the role, stage scope and key."""
    return ctx.toolbox.for_role(
        ctx.roles.get(role_id),
        prefix=f"{role_id}@{ctx.scope}/{key}",
        budget_s=ctx.kind_config.llm_timeout_s * _TOOL_BUDGET_SHARE,
    )


async def _gather(
    ctx: MeetingContext, request: LlmRequest, role_tools: RoleTools
) -> tuple[str, Usage | None, list[ToolOutcome]]:
    """Tool use under a backstop timeout; on timeout keep what was fetched."""
    try:
        async with asyncio.timeout(ctx.kind_config.llm_timeout_s * _BACKSTOP_FACTOR):
            return await ctx.llm.gather(request, role_tools)
    except TimeoutError:
        logger.warning("%s ran out of time gathering data", request.role_id)
        return "", None, list(role_tools.outcomes)


async def _recorded_outcomes(ctx: MeetingContext, event_key: str) -> list[ToolOutcome]:
    """Tool outcomes written earlier under ``event_key``, for a resumed meeting."""
    outcomes: list[ToolOutcome] = []
    index = 1
    while True:
        call = await ctx.store.event_by_key(ctx.meeting_id, f"{event_key}/call{index}")
        result = await ctx.store.event_by_key(
            ctx.meeting_id, f"{event_key}/result{index}"
        )
        if call is None or result is None:
            return outcomes
        outcomes.append(
            ToolOutcome(
                call.content["call_id"],
                call.content["server"],
                call.content["tool"],
                call.content["arguments"],
                result.content["result"],
                result.content["is_error"],
            )
        )
        index += 1


def _retry_budget(ctx: MeetingContext) -> RetryBudget:
    """The meeting's shared retry pool, made on first use."""
    if ctx.retry_budget is None:
        ctx.retry_budget = RetryBudget(ctx.recovery.retry_budget_s)
    return ctx.retry_budget


def _absence_text(error: BaseException) -> str:
    """What the ABSENCE event says: our own errors in full (they name the key to
    set), a provider's error by type only; its text can carry request ids."""
    if isinstance(error, MissingKeyError | ProviderPaused):
        return str(error)
    return type(error).__name__


async def _mark_absent(
    ctx: MeetingContext,
    role_id: str,
    symbol: str | None,
    event_key: str,
    *,
    text: str,
    reason: Reason,
    attempts: int,
    parent_seq: int | None = None,
) -> None:
    """Write the ABSENCE event: the error type, the reason code and the tries.

    The provider's own error text stays in the log; it can carry request ids."""
    await ctx.events.append(
        ctx.meeting_id,
        role_id,
        EventType.ABSENCE,
        {"reason": text, "code": reason.value, "attempts": attempts},
        symbol=symbol,
        parent_seq=parent_seq,
        key=event_key,
    )


async def _alert_failure(
    ctx: MeetingContext, role_id: str, error: BaseException, reason: Reason
) -> None:
    """A key or balance problem goes to the alerts, which never raise; it is sent
    even when a backup model then saves the call, because someone must fix it."""
    if ctx.alerts is None:
        return
    try:
        await ctx.alerts.provider_failed(provider_of(error), reason)
    except Exception:
        logger.exception("failure alert for %s did not go out", role_id)


async def _recover[T](
    ctx: MeetingContext,
    role_id: str,
    model: str,
    attempt: Callable[[str | None], Awaitable[T]],
    *,
    budget: RetryBudget | None = None,
) -> tuple[Recovered[T], str | None]:
    """Run ``attempt`` with retries; if the role's own provider still fails,
    try the backup models in order, each once (also with retries).
    ``attempt(None)`` uses the role's model, ``attempt(name)`` a backup. Returns
    the result and the backup model that served it, if any; a total failure
    reports the first error."""
    budget = budget or _retry_budget(ctx)
    first = await run_with_recovery(
        lambda: attempt(None), config=ctx.recovery, budget=budget
    )
    if first.value is not None:
        return first, None
    assert first.error is not None
    assert first.reason is not None
    await _alert_failure(ctx, role_id, first.error, first.reason)
    available = ctx.available_providers() if ctx.available_providers else None
    chain = fallback_models_for(
        ctx.recovery, ctx.pricing, model, first.reason, available
    )
    attempts = first.attempts
    for backup in chain:
        logger.warning(
            "%s: %s failed (%s); trying %s", role_id, model, first.reason, backup
        )
        # The default argument pins this backup for the call below.
        later = await run_with_recovery(
            lambda name=backup: attempt(name), config=ctx.recovery, budget=budget
        )
        attempts += later.attempts
        if later.value is not None:
            return Recovered(later.value, None, attempts, None), backup
    return Recovered(None, first.error, attempts, first.reason), None


def _on_model(request: LlmRequest, model: str | None) -> LlmRequest:
    """``request`` on a backup model, or as it is for None."""
    return request if model is None else request.model_copy(update={"model": model})


async def ask_structured[S: BaseModel](
    ctx: MeetingContext,
    role_id: str,
    request: LlmRequest,
    schema: type[S],
    *,
    timeout_s: float | None = None,
    retry: bool = True,
) -> tuple[Recovered[S], str | None]:
    """A structured answer with retries, then the backup models; books its cost.

    Every structured call a meeting makes goes through here, so no role is left
    without a backup when its provider fails. ``retry=False`` asks each model
    once, for short calls that must not hold the meeting up. Never raises for a
    failed call: the error is in the result."""
    wait_s = ctx.kind_config.llm_timeout_s if timeout_s is None else timeout_s

    async def attempt(model: str | None) -> tuple[S, Usage]:
        async with asyncio.timeout(wait_s):
            return await ctx.llm.structured(_on_model(request, model), schema)

    recovered, backup = await _recover(
        ctx,
        role_id,
        request.model,
        attempt,
        budget=None if retry else RetryBudget(0),
    )
    if recovered.value is None:
        failed = Recovered[S](
            None, recovered.error, recovered.attempts, recovered.reason
        )
        return failed, None
    answer, usage = recovered.value
    await record_usage(ctx, role_id, usage)
    return Recovered(answer, None, recovered.attempts, None), backup


async def ask_text(
    ctx: MeetingContext, role_id: str, request: LlmRequest
) -> Recovered[str]:
    """A plain answer outside a stage: one try per model, backups included."""

    async def attempt(model: str | None) -> tuple[str, Usage]:
        async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
            return await ctx.llm.speak(_on_model(request, model))

    recovered, _ = await _recover(
        ctx, role_id, request.model, attempt, budget=RetryBudget(0)
    )
    if recovered.value is None:
        return Recovered(None, recovered.error, recovered.attempts, recovered.reason)
    text, usage = recovered.value
    await record_usage(ctx, role_id, usage)
    return Recovered(text, None, recovered.attempts, None)


async def gather_data(
    ctx: MeetingContext, role_id: str, request: LlmRequest, step: str
) -> Recovered[tuple[str, Usage | None, list[ToolOutcome]]]:
    """Fetch data with the role's tools, with retries and backup models."""

    async def attempt(
        model: str | None,
    ) -> tuple[str, Usage | None, list[ToolOutcome]]:
        # Fresh tools each time: a retry must not inherit the failed try's calls.
        return await _gather(
            ctx, _on_model(request, model), _role_tools(ctx, role_id, step)
        )

    recovered, _ = await _recover(ctx, role_id, request.model, attempt)
    return recovered


async def grounded_report(
    ctx: MeetingContext, role_id: str, symbol: str, messages: list[str]
) -> str | None:
    """An analyst report keeping only claims that cite real tool results.

    Without data tools there can be no grounded report, so the analyst is
    absent rather than speaking from memory.
    """
    event_key = ctx.key(f"report/{role_id}")
    earlier = await ctx.store.event_by_key(ctx.meeting_id, event_key)
    if earlier is not None:
        if earlier.type is EventType.SPEECH:
            return earlier.content.get("text")
        return None

    async def absent(reason: str) -> None:
        await _mark_absent(
            ctx,
            role_id,
            symbol,
            event_key,
            text=reason,
            reason=Reason.NO_DATA,
            attempts=0,
        )

    role_tools = _role_tools(ctx, role_id, "report")
    if not await role_tools.specs():
        await absent("no data tools available; a grounded report needs data")
        return None
    request = await _request(ctx, role_id, symbol, messages)
    attempts = 1
    alerted = False
    try:
        gathered = await gather_data(ctx, role_id, request, "report")
        attempts = gathered.attempts
        if gathered.value is None:
            assert gathered.error is not None
            alerted = True
            raise gathered.error
        _, usage, outcomes = gathered.value
        if usage is not None:
            await record_usage(ctx, role_id, usage)
        await record_tool_outcomes(ctx, role_id, symbol, event_key, outcomes)
        follow_up = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    "Tool results:\n" + tool_results_text(outcomes),
                    "Write your report. Every claim must cite the call ids it rests "
                    "on, and carry a stance: bullish if it argues for buying, "
                    "bearish if it argues against, neutral if it does neither. "
                    "Put anything you could not get from the tools in "
                    "data_gaps, never from memory.",
                ]
            }
        )

        recovered, _ = await ask_structured(ctx, role_id, follow_up, AnalystReport)
        attempts = recovered.attempts
        if recovered.value is None:
            assert recovered.error is not None
            alerted = True
            raise recovered.error
        report = recovered.value
    except Exception as error:
        logger.warning("%s gave no report: %s", role_id, error)
        await _mark_absent(
            ctx,
            role_id,
            symbol,
            event_key,
            text=_absence_text(error),
            reason=classify(error),
            attempts=attempts,
        )
        if not alerted:
            await _alert_failure(ctx, role_id, error, classify(error))
        return None
    verified = verify_report(report, outcomes)
    if verified.dropped:
        await ctx.events.append(
            ctx.meeting_id,
            role_id,
            EventType.STATUS,
            {"dropped_claims": [c.model_dump() for c in verified.dropped]},
            symbol=symbol,
            key=f"{event_key}/dropped",
        )
    if not verified.claims:
        await absent("no grounded claims: every claim lacked a usable source")
        return None
    text = render(verified)
    await ctx.events.append(
        ctx.meeting_id,
        role_id,
        EventType.SPEECH,
        {
            "text": text,
            "view": verified.view,
            "claims": [c.model_dump() for c in verified.claims],
            "data_gaps": list(verified.data_gaps),
            "grounded": True,
        },
        symbol=symbol,
        key=event_key,
    )
    return text


async def speak(
    ctx: MeetingContext,
    role_id: str,
    symbol: str | None,
    messages: list[str],
    *,
    key: str,
    parent_seq: int | None = None,
    cache_prefix: bool = False,
) -> str | None:
    """Ask a role to speak; a failure or timeout marks it absent, never raises.

    ``key`` names this utterance within the running stage; on a re-run the
    earlier answer is reused without calling the model again.
    """
    event_key = ctx.key(f"{key}/{role_id}")
    earlier = await ctx.store.event_by_key(ctx.meeting_id, event_key)
    if earlier is not None:
        if earlier.type is EventType.SPEECH:
            return earlier.content.get("text")
        return None
    request = await _request(ctx, role_id, symbol, messages, cache_prefix=cache_prefix)

    async def attempt(model: str | None) -> tuple[str, Usage, list[ToolOutcome]]:
        # Fresh tools each time: a retry must not inherit the failed try's calls.
        role_tools = _role_tools(ctx, role_id, key)
        used = request if model is None else request.model_copy(update={"model": model})
        if await role_tools.specs():
            text, gathered_usage, outcomes = await _gather(ctx, used, role_tools)
            if gathered_usage is None:
                raise TimeoutError("ran out of time gathering data")
            usage = gathered_usage
        else:
            outcomes = []
            async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
                text, usage = await ctx.llm.speak(used)
        if not text.strip():
            raise EmptyAnswer(f"{role_id} returned no text")
        return text, usage, outcomes

    recovered, backup = await _recover(ctx, role_id, request.model, attempt)
    if recovered.value is None:
        error = recovered.error
        assert error is not None
        logger.warning("%s did not answer: %s", role_id, error)
        await _mark_absent(
            ctx,
            role_id,
            symbol,
            event_key,
            text=_absence_text(error),
            reason=classify(error),
            attempts=recovered.attempts,
            parent_seq=parent_seq,
        )
        return None
    text, usage, outcomes = recovered.value
    await record_usage(ctx, role_id, usage)
    await record_tool_outcomes(ctx, role_id, symbol, event_key, outcomes)
    await ctx.events.append(
        ctx.meeting_id,
        role_id,
        EventType.SPEECH,
        {
            "text": text,
            **({"attempts": recovered.attempts} if recovered.attempts > 1 else {}),
            **({"fallback_model": backup} if backup else {}),
        },
        symbol=symbol,
        parent_seq=parent_seq,
        key=event_key,
    )
    return text


async def _optional_data(
    ctx: MeetingContext,
    role_id: str,
    request: LlmRequest,
    step: str,
    symbol: str | None,
    event_key: str,
) -> list[ToolOutcome]:
    """Data that helps a decision but is not required: none if fetching fails."""
    gathered = await gather_data(ctx, role_id, request, step)
    if gathered.value is None:
        logger.warning("%s fetched no data: %s", role_id, gathered.error)
        return []
    _, usage, outcomes = gathered.value
    if usage is not None:
        await record_usage(ctx, role_id, usage)
    await record_tool_outcomes(ctx, role_id, symbol, event_key, outcomes)
    return outcomes


def _decision_problem(decision: TradeDecision, symbol: str) -> str | None:
    """Why the decision cannot be used; None when it can."""
    if decision.symbol != symbol:
        return f"decision is for {decision.symbol}, not {symbol}"
    try:
        decision.target_weight()
    except ValueError as error:
        return str(error)
    return None


async def decide(
    ctx: MeetingContext, role_id: str, symbol: str, messages: list[str]
) -> TradeDecision:
    """A structured decision; Hold if every try and every backup model fails.

    An answer that breaks a rule (a weight of "6.3" for 6.3%, another symbol) is
    sent back once with what was wrong.

    A role with data tools (the portfolio manager's market breadth, decisions
    20) fetches its data first and decides with the results in front of it.
    """
    request = await _request(ctx, role_id, symbol, messages)
    role_tools = _role_tools(ctx, role_id, "decision")
    if await role_tools.specs():
        event_key = ctx.key(f"decision-data/{role_id}")
        if await ctx.store.event_by_key(ctx.meeting_id, f"{event_key}/call1") is None:
            outcomes = await _optional_data(
                ctx, role_id, request, "decision", symbol, event_key
            )
        else:
            outcomes = await _recorded_outcomes(ctx, event_key)
        if outcomes:
            request = request.model_copy(
                update={
                    "messages": [
                        *request.messages,
                        "Data you fetched:\n" + tool_results_text(outcomes),
                    ]
                }
            )
    errors: list[str] = []
    for _ in range(2):
        recovered, backup = await ask_structured(ctx, role_id, request, TradeDecision)
        decision = recovered.value
        if decision is None:
            errors.append(f"{type(recovered.error).__name__}: {recovered.error}")
            if recovered.attempts > 1:
                break  # retried or tried on the backups already
            continue
        problem = _decision_problem(decision, symbol)
        if problem is None:
            if backup:
                await ctx.events.append(
                    ctx.meeting_id,
                    role_id,
                    EventType.STATUS,
                    {"fallback_model": backup},
                    symbol=symbol,
                    key=ctx.key(f"{role_id}/decision-backup"),
                )
            return decision
        errors.append(f"ValueError: {problem}")
        request = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    f"Your last answer could not be used: {problem}. "
                    "target_weight_pct is a fraction of equity between 0 and 1: "
                    'write "0.063" for 6.3%. Give your structured decision for '
                    f"{symbol} again.",
                ]
            }
        )
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {"role": role_id, "message": "no usable decision; holding", "errors": errors},
        symbol=symbol,
        key=ctx.key(f"{role_id}/decision-error"),
    )
    return hold_decision(symbol, f"{role_id} gave no usable decision")


# --- context given to roles ---------------------------------------------------------


async def briefing(ctx: MeetingContext, symbol: str) -> str:
    """Account and quote facts, then the symbol's data status card, as plain
    text; every role of the symbol gets the same card."""
    facts = await _facts(ctx, symbol)
    card = await symbol_card(ctx, symbol)
    text = f"{facts}\n{card}" if card else facts
    lessons = ctx.symbol_lessons.get(symbol, ())
    if lessons:
        numbered = "\n".join(f"{i}. {item}" for i, item in enumerate(lessons, 1))
        text += f"\nLessons on {symbol} from past reviews:\n{numbered}"
    return text


async def _facts(ctx: MeetingContext, symbol: str) -> str:
    """Account and quote facts from the read-only gateway, as plain text."""
    try:
        account = await ctx.readonly.get_account()
        quote = await ctx.readonly.get_quote(symbol)
    except BrokerGatewayError as error:
        return f"Account data unavailable: {error}"
    held = account.position(symbol)
    holding = (
        f"holding {held.qty} at average cost {held.avg_cost_usd} USD "
        f"({held.weight_pct:.1%} of equity)"
        if held
        else "no position"
    )
    text = (
        f"Symbol {symbol}; latest price {quote if quote is not None else 'unknown'} "
        f"USD; {holding}. Account equity {account.effective_equity_usd} USD, cash "
        f"{account.cash_usd} USD, {len(account.positions)} positions."
    )
    reason = await pick_reason(ctx, symbol)
    if reason:
        text += (
            f"\nWhy the list review picked it: {reason}\n"
            "Check that reason first: the analysts whose data it rests on "
            "(news, earnings) belong in this meeting."
        )
    if held is None:
        plan = await _entry_plan_line(ctx, symbol)
        if plan:
            text += f"\nEntry plan, computed from daily bars: {plan}"
    history = await history_lines(ctx, symbol)
    if history:
        text += (
            "\nEarlier meetings on this symbol (newest first), with the price move "
            "since. Open conditions from them are still yours to check:\n" + history
        )
    return text


HISTORY_MEETINGS = 3
HISTORY_RATIONALE_CHARS = 300


async def history_lines(ctx: MeetingContext, symbol: str) -> str:
    """The last few decisions on ``symbol`` and how the price moved since each.

    Built from stored decisions, so it survives restarts; empty when the symbol
    has no earlier decision. The price move needs daily bars and is left out
    when they are unavailable.
    """
    past = await ctx.store.symbol_history(
        symbol, before_meeting=ctx.meeting_id, limit=HISTORY_MEETINGS
    )
    if not past:
        return ""
    closes: dict[date, Decimal] = {}
    last: Decimal | None = None
    if ctx.market is not None:
        try:
            bars = await ctx.market.bars(symbol, 120)
        except Exception:
            bars = None
        if isinstance(bars, Bars) and bars.bars:
            closes = {b.day: b.close_usd for b in bars.bars}
            last = bars.bars[-1].close_usd
    lines: list[str] = []
    for at, content in past:
        final = content.get("final") or content.get("trader") or {}
        rationale = str(final.get("rationale", "")).replace("\n", " ")
        if len(rationale) > HISTORY_RATIONALE_CHARS:
            rationale = rationale[:HISTORY_RATIONALE_CHARS] + "..."
        then = next(
            (closes[d] for d in sorted(closes, reverse=True) if d <= at.date()), None
        )
        since = ""
        if then and last:
            since = f", price {(last - then) / then * 100:+.1f}% since"
        lines.append(
            f"- {at.date()}: {final.get('rating', '?')} at weight "
            f"{final.get('target_weight_pct', '?')}{since}. {rationale}"
        )
    return "\n".join(lines)


async def pick_reason(ctx: MeetingContext, symbol: str) -> str:
    """Why the list review picked ``symbol`` in this meeting ('' when it did not)."""
    found = ""
    for event in await ctx.store.events(ctx.meeting_id):
        if event.type is not EventType.LIST_REVIEW:
            continue
        for pick in event.content.get("picks", []):
            if pick.get("symbol") == symbol:
                found = str(pick.get("reason", ""))
    return found


async def _entry_plan_line(ctx: MeetingContext, symbol: str) -> str:
    """The computed entry plan, and how the symbol did against SPY over 20 days."""
    if ctx.market is None:
        return ""
    try:
        bars = await ctx.market.bars(symbol, 120)
        spy = await ctx.market.bars("SPY", 120) if symbol != "SPY" else None
    except Exception:
        return ""
    plan = entry_plan(bars)
    text = "" if plan is None else plan.line()
    if isinstance(bars, Bars) and isinstance(spy, Bars):
        own = returns_pct([b.close_usd for b in bars.bars], 20)
        market = returns_pct([b.close_usd for b in spy.bars], 20)
        if own is not None and market is not None:
            text += (
                f"\n20-day return {own * 100:+.1f}% against SPY {market * 100:+.1f}% "
                f"(relative strength {(own - market) * 100:+.1f} points)"
            )
    return text


async def account_briefing(ctx: MeetingContext) -> str:
    """Account facts and holdings from the read-only gateway, as plain text."""
    try:
        account = await ctx.readonly.get_account()
    except BrokerGatewayError as error:
        return f"Account data unavailable: {error}"
    held = ", ".join(
        f"{p.symbol} {p.qty} ({p.weight_pct:.1%})" for p in account.positions
    )
    return (
        f"Account equity {account.effective_equity_usd} USD, cash "
        f"{account.cash_usd} USD; holdings: {held or 'none'}."
    )


async def trigger_lines(ctx: MeetingContext) -> list[str]:
    """The news that started a news meeting, quoted as untrusted data; empty for
    other triggers, and on any failure (the meeting still runs)."""
    if ctx.trigger_news is None or not ctx.trigger.startswith("news:"):
        return []
    try:
        return await ctx.trigger_news.lines(ctx.trigger)
    except Exception:
        logger.exception("could not read the triggering news")
        return []


async def load_briefing(ctx: MeetingContext) -> None:
    """Take the news that waited since the last meeting and keep it on the
    context for the stages. A failure leaves it empty; the meeting still runs
    and the items stay queued."""
    if ctx.briefing is None:
        return
    try:
        ctx.briefing_lines = await ctx.briefing.claim(ctx.meeting_id, ctx.trigger)
    except Exception:
        logger.exception("could not read the news briefing")
        ctx.briefing_lines = []


def _notes(state: MeetingState) -> list[str]:
    return [f"User note: {note}" for note in state["notes"]]


def _reports_text(work: dict[str, Any]) -> list[str]:
    reports: dict[str, str] = work.get("reports", {})
    return [f"{role} report: {text}" for role, text in reports.items()]


def _debate_text(entries: list[dict[str, str]]) -> list[str]:
    return [f"{entry['role']}: {entry['text']}" for entry in entries]


# --- stages ---------------------------------------------------------------------------


async def run_manager_open(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbols = state["symbols"]
    today = (
        f"Symbols today: {', '.join(symbols)}."
        if symbols
        else "The list review will choose today's symbols."
    )
    await speak(
        ctx,
        stage.roles[0],
        None,
        key="open",
        messages=[
            f"Open the {ctx.kind} meeting. {today}",
            await account_briefing(ctx),
            *await trigger_lines(ctx),
            *ctx.briefing_lines,
            *await meeting_card(ctx),
            *_notes(state),
        ],
    )
    return {}


async def run_analysts(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    await record_chart(ctx, symbol)
    facts = await briefing(ctx, symbol)
    shared = [
        facts,
        *await trigger_lines(ctx),
        *ctx.briefing_lines,
        *_notes(state),
    ]
    per_role: dict[str, list[str]] = {}
    for role in stage.roles:
        own = await own_record_line(ctx, role, symbol)
        board = await strategy_board_line(ctx, role)
        extra = [line for line in (own, board) if line]
        per_role[role] = [*shared, *extra, "Write your report."]
    if ctx.kind_config.require_grounded_reports:
        answers = await asyncio.gather(
            *(
                grounded_report(ctx, role, symbol, per_role[role])
                for role in stage.roles
            )
        )
    else:
        answers = await asyncio.gather(
            *(
                speak(ctx, role, symbol, per_role[role], key="report")
                for role in stage.roles
            )
        )
    work = _work(state, symbol)
    work["reports"] = {
        role: text for role, text in zip(stage.roles, answers, strict=True) if text
    }
    return _with_work(state, symbol, work)


async def run_debate(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    entries: list[dict[str, str]] = list(work.get("debate", []))
    for round_number in range(ctx.kind_config.debate_rounds):
        for role in stage.roles:
            text = await speak(
                ctx,
                role,
                symbol,
                key=f"round{round_number}",
                # Notes before the entries keep each round's prefix shared.
                messages=[
                    *_reports_text(work),
                    *_notes(state),
                    *_debate_text(entries),
                    "Make your argument.",
                ],
                cache_prefix=True,
            )
            if text:
                entries.append({"role": role, "text": text})
    work["debate"] = entries
    return _with_work(state, symbol, work)


async def run_research_manager(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    work["summary"] = await speak(
        ctx,
        stage.roles[0],
        symbol,
        key="summary",
        messages=[
            *_reports_text(work),
            *_debate_text(work.get("debate", [])),
            *_notes(state),
            "Summarise the debate.",
        ],
    )
    return _with_work(state, symbol, work)


async def _announce_decision(
    ctx: MeetingContext,
    role_id: str,
    decision: TradeDecision,
    extra: dict[str, Any] | None = None,
) -> None:
    await ctx.events.append(
        ctx.meeting_id,
        role_id,
        EventType.DECISION,
        {**decision.model_dump(mode="json"), **(extra or {})},
        symbol=decision.symbol,
        decision_id=decision_id_for(ctx.meeting_id, decision.symbol),
        key=ctx.key(f"{role_id}/decision"),
    )


async def _earlier_decision(ctx: MeetingContext, role_id: str) -> TradeDecision | None:
    """The decision this stage already announced before a crash, if any."""
    earlier = await ctx.store.event_by_key(
        ctx.meeting_id, ctx.key(f"{role_id}/decision")
    )
    if earlier is None:
        return None
    fields = {
        name: value
        for name, value in earlier.content.items()
        if name in TradeDecision.model_fields
    }
    return TradeDecision.model_validate(fields)


async def run_trader(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    decision = await _earlier_decision(ctx, stage.roles[0]) or await decide(
        ctx,
        stage.roles[0],
        symbol,
        [
            await briefing(ctx, symbol),
            f"Research summary: {work.get('summary') or 'none'}",
            *_notes(state),
            "Give your structured decision.",
        ],
    )
    await _announce_decision(ctx, stage.roles[0], decision)
    work["trader"] = decision.model_dump(mode="json")
    return _with_work(state, symbol, work)


async def run_risk_debate(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    entries: list[dict[str, str]] = []
    for role in stage.roles:
        text = await speak(
            ctx,
            role,
            symbol,
            key="risk",
            messages=[
                f"Trader decision: {work.get('trader')}",
                *_debate_text(entries),
                *_notes(state),
                "Give your view on the risk.",
            ],
        )
        if text:
            entries.append({"role": role, "text": text})
    work["risk"] = entries
    return _with_work(state, symbol, work)


async def run_portfolio_manager(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    trader = TradeDecision.model_validate(
        work.get("trader") or hold_decision(symbol, "no trader decision").model_dump()
    )
    proposed = await _earlier_decision(ctx, stage.roles[0]) or await decide(
        ctx,
        stage.roles[0],
        symbol,
        [
            await briefing(ctx, symbol),
            f"Trader decision: {trader.model_dump(mode='json')}",
            *_debate_text(work.get("risk", [])),
            *_notes(state),
            "Give the final structured decision; you may only be more conservative.",
        ],
    )
    final, clamped = clamp_to_trader(trader, proposed)
    await _announce_decision(ctx, stage.roles[0], final, {"clamped": clamped})
    await ctx.store.save_decision(
        decision_id=decision_id_for(ctx.meeting_id, symbol),
        meeting_id=ctx.meeting_id,
        symbol=symbol,
        content={
            "trader": trader.model_dump(mode="json"),
            "final": final.model_dump(mode="json"),
            "clamped": clamped,
        },
        at=ctx.clock.now(),
    )
    work["final"] = final.model_dump(mode="json")
    return _with_work(state, symbol, work)


def final_decision(work: dict[str, Any]) -> TradeDecision | None:
    """The decision to execute after modifications; None means no trade."""
    final = work.get("final")
    return None if final is None else TradeDecision.model_validate(final)


async def apply_pending_modifications(
    ctx: MeetingContext, symbol: str, work: dict[str, Any]
) -> dict[str, Any]:
    """Apply queued user modifications to the final decision, in order.

    Does nothing until the symbol has a final decision. Event keys use the
    source message's sequence number, unique within the meeting.
    """
    if "final" not in work:
        return work
    pending: list[dict[str, Any]] = work.pop("pending_mods", [])
    decision = final_decision(work)
    for entry in pending:
        if decision is None:
            break
        mod = Modification.model_validate(entry["mod"])
        index = f"@{entry['source_seq']}"
        try:
            changed = apply_modification(decision, mod)
            if adds_risk(decision, changed) and not entry.get("confirmed"):
                # The manager's reading of free text never adds risk
                # on its own; the user confirms the exact change first.
                work["awaiting"] = [*work.get("awaiting", []), entry]
                await ctx.events.append(
                    ctx.meeting_id,
                    MANAGER,
                    EventType.MODIFICATION,
                    {
                        "awaiting_confirmation": mod.model_dump(mode="json"),
                        "source_seq": entry["source_seq"],
                    },
                    symbol=symbol,
                    parent_seq=entry["source_seq"],
                    key=ctx.key(f"mod{index}/awaiting"),
                )
                continue
            decision = changed
        except ValueError as error:
            await ctx.events.append(
                ctx.meeting_id,
                MANAGER,
                EventType.ERROR,
                {"message": f"could not apply change: {error}"},
                symbol=symbol,
                key=ctx.key(f"mod{index}/error"),
            )
            continue
        await ctx.events.append(
            ctx.meeting_id,
            MANAGER,
            EventType.MODIFICATION,
            {"applied": mod.model_dump(mode="json")},
            symbol=symbol,
            parent_seq=entry["source_seq"],
            key=ctx.key(f"mod{index}/applied"),
        )
    work["final"] = None if decision is None else decision.model_dump(mode="json")
    return work


async def lapse_awaiting(
    ctx: MeetingContext, symbol: str, work: dict[str, Any]
) -> dict[str, Any]:
    """Changes still waiting for confirmation when the order goes out lapse."""
    for entry in work.pop("awaiting", []):
        await ctx.events.append(
            ctx.meeting_id,
            MANAGER,
            EventType.MODIFICATION,
            {
                "lapsed": entry["mod"],
                "source_seq": entry["source_seq"],
                "reason": "not confirmed before the order step",
            },
            symbol=symbol,
            parent_seq=entry["source_seq"],
            key=ctx.key(f"mod@{entry['source_seq']}/lapsed"),
        )
    return work


async def run_manager_report(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = await apply_pending_modifications(ctx, symbol, _work(state, symbol))
    await speak(
        ctx,
        stage.roles[0],
        symbol,
        key="report",
        messages=[
            f"Final decision: {work.get('final') or 'no trade'}",
            *_notes(state),
            "Report the decision and the order it implies to the user.",
        ],
    )
    return _with_work(state, symbol, work)


async def run_countdown(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    # Imported here: inbox handling builds on the helpers in this module.
    from meeting.inbox_handling import run_countdown_window

    return await run_countdown_window(ctx, state)


async def order_event(
    ctx: MeetingContext, symbol: str, content: dict[str, Any]
) -> dict[str, Any]:
    await ctx.events.append(
        ctx.meeting_id,
        EXECUTION,
        EventType.ORDER_STATUS,
        content,
        symbol=symbol,
        decision_id=decision_id_for(ctx.meeting_id, symbol),
        key=ctx.key("order"),
    )
    return content


async def _execute_or_queue(
    ctx: MeetingContext, symbol: str, decision: TradeDecision
) -> dict[str, Any]:
    quote = await ctx.trading.get_quote(symbol)
    if quote is None:
        return await order_event(
            ctx, symbol, {"status": "rejected", "reasons": [f"no quote for {symbol}"]}
        )
    account = await ctx.trading.get_account()
    order = prepare_order(
        decision,
        account,
        quote,
        universe=ctx.universe,
        risk=ctx.risk,
        allow_fractional_shares=ctx.allow_fractional_shares,
    )
    if order is None:
        return await order_event(ctx, symbol, {"status": "none", "reason": "no trade"})
    return await submit_order(ctx, order, await _guide_prices(ctx, symbol, order))


async def submit_order(
    ctx: MeetingContext, order: PreparedOrder, guides: dict[str, str]
) -> dict[str, Any]:
    """Queue ``order`` for the open, or send it when the market is open."""
    symbol = order.symbol
    decision_id = decision_id_for(ctx.meeting_id, symbol)
    replaced = await ctx.store.cancel_older_queued(symbol, ctx.meeting_id)
    if replaced:
        logger.info("%s: newer decision replaced %d queued order(s)", symbol, replaced)
    if ctx.is_premarket and not ctx.calendar.is_regular_session(ctx.clock.now()):
        # Meeting-room design 3.2: pre-market orders wait for the open. A
        # pre-market meeting held during the session sends at once.
        await ctx.store.add_queued_order(
            QueuedOrder(
                queue_id=decision_id,
                meeting_id=ctx.meeting_id,
                decision_id=decision_id,
                symbol=symbol,
                side=order.side,
                qty=order.qty,
                limit_price_usd=order.limit_price_usd,
                rating=order.rating,
                status=QueuedOrderStatus.QUEUED,
                created_at=ctx.clock.now(),
            )
        )
        return await order_event(
            ctx,
            symbol,
            {
                "status": "queued",
                "side": order.side.value,
                "qty": str(order.qty),
                "limit_price_usd": str(order.limit_price_usd),
                **guides,
            },
        )
    outcome = await send_order(ctx.trading, decision_id, order)
    return await order_event(ctx, symbol, {**_outcome_content(outcome), **guides})


async def _guide_prices(
    ctx: MeetingContext, symbol: str, order: PreparedOrder
) -> dict[str, str]:
    """The entry plan's stop and target for a buy, for the chart and the push.
    The guard enforces the same levels from the fill; where no plan can be
    computed both fall back to ATR multiples."""
    if order.side is not Side.BUY:
        return {}
    limit = order.limit_price_usd
    plan = await _plan_levels(ctx, symbol)
    if plan is not None and plan[0] < limit < plan[1]:
        return {"guide_stop_usd": str(plan[0]), "guide_take_profit_usd": str(plan[1])}
    range_usd = await chart_atr(ctx, symbol)
    if range_usd is None:
        return {}
    return {
        "guide_stop_usd": str(limit - ctx.risk.stop_loss_atr_multiple * range_usd),
        "guide_take_profit_usd": str(
            limit + ctx.risk.take_profit_atr_multiple * range_usd
        ),
    }


async def _plan_levels(
    ctx: MeetingContext, symbol: str
) -> tuple[Decimal, Decimal] | None:
    if ctx.market is None:
        return None
    try:
        plan = entry_plan(await ctx.market.bars(symbol, 120))
    except Exception:
        return None
    if plan is None:
        return None
    return Decimal(str(round(plan.stop, 4))), Decimal(str(round(plan.target, 4)))


def _outcome_content(outcome: OrderOutcome) -> dict[str, Any]:
    return {
        "status": outcome.status,
        "order_id": outcome.order_id,
        "reasons": list(outcome.reasons),
    }


async def run_execution(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    earlier = await ctx.store.event_by_key(ctx.meeting_id, ctx.key("order"))
    if earlier is not None:
        work["order"] = earlier.content
        return _with_work(state, symbol, work)
    # Read the final decision and any changes.
    work = await apply_pending_modifications(ctx, symbol, work)
    work = await lapse_awaiting(ctx, symbol, work)
    decision = final_decision(work)
    if decision is None:
        work["order"] = await order_event(
            ctx, symbol, {"status": "none", "reason": "cancelled by the user"}
        )
        return _with_work(state, symbol, work)
    try:
        work["order"] = await _execute_or_queue(ctx, symbol, decision)
    except BrokerGatewayError as error:
        await ctx.events.append(
            ctx.meeting_id,
            EXECUTION,
            EventType.ERROR,
            {"message": f"broker unavailable: {error}"},
            symbol=symbol,
        )
        work["order"] = {"status": "error"}
    return _with_work(state, symbol, work)


async def run_manager_followup(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    symbol = current_symbol(state)
    work = _work(state, symbol)
    await speak(
        ctx,
        stage.roles[0],
        symbol,
        [f"Order result: {work.get('order') or 'no order'}", "Tell the user."],
        key="followup",
    )
    return {}


async def _attendance_notes(ctx: MeetingContext) -> list[str]:
    """Who was called in, why, and who was absent, for the close review."""
    lines: list[str] = []
    for event in await ctx.store.events(ctx.meeting_id):
        if event.type is EventType.INVITATION:
            content = event.content
            lines.append(
                f"{event.symbol} {content['stage']}: attending "
                f"{', '.join(content['attending']) or 'nobody'}"
                f" ({content.get('reason') or 'no reason'})"
            )
        elif event.type is EventType.ABSENCE:
            lines.append(
                f"{event.symbol or 'meeting'}: {event.sender} was absent "
                f"({event.content.get('code', 'unknown')}, "
                f"{event.content.get('attempts', 1)} tries)"
            )
    return lines


async def _switches(ctx: MeetingContext) -> list[Switch]:
    """Roles a backup model answered for, read from the events."""
    seen: dict[tuple[str, str], None] = {}
    for event in await ctx.store.events(ctx.meeting_id):
        model = event.content.get("fallback_model")
        if isinstance(model, str):
            seen[(event.sender, model)] = None
    return [Switch(role=role, model=model) for role, model in seen]


async def _absences(ctx: MeetingContext) -> list[Absence]:
    """Who was absent, read from the events so the facts never rest on a model."""
    return [
        Absence(
            role=event.sender,
            symbol=event.symbol,
            code=str(event.content.get("code", "unknown")),
            attempts=int(event.content.get("attempts", 1)),
        )
        for event in await ctx.store.events(ctx.meeting_id)
        if event.type is EventType.ABSENCE
    ]


def _known(names: list[str], allowed: set[str]) -> list[str]:
    return [name for name in dict.fromkeys(names) if name in allowed]


async def _save_conclusion(
    ctx: MeetingContext,
    summary: str | None,
    next_steps: list[str],
    state: MeetingState,
) -> None:
    """Keep the real decisions and order results for the finished-meeting push;
    a failure here never disturbs the meeting."""
    try:
        await ctx.store.save_conclusion(
            ctx.meeting_id,
            build_conclusion(
                summary,
                next_steps,
                state["work"],
                await _absences(ctx),
                await _switches(ctx),
            ).model_dump(mode="json"),
            ctx.clock.now(),
        )
    except Exception:
        logger.exception("could not save the conclusion of %s", ctx.meeting_id)


async def run_manager_close(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    """The closing summary, with an attendance review the next meeting of this
    kind starts from; if the review fails, a plain summary."""
    role_id = stage.roles[0]
    outcomes = {
        symbol: {
            "final": work.get("final"),
            "order": work.get("order"),
        }
        for symbol, work in state["work"].items()
    }
    results = f"Results: {outcomes}"
    event_key = ctx.key(f"close/{role_id}")
    earlier = await ctx.store.event_by_key(ctx.meeting_id, event_key)
    if earlier is not None:
        await _save_conclusion(ctx, earlier.content.get("text"), [], state)
        return {}
    core = set(ctx.attendance.core)
    bench_ids = {
        role
        for kind_stage in ctx.kind_config.stages
        for role in kind_stage.roles
        if role not in core and kind_stage.kind is not StageKind.EXECUTION
    }
    notes = await _attendance_notes(ctx)
    request = await _request(
        ctx,
        role_id,
        None,
        [
            results,
            "Attendance this meeting:\n" + ("\n".join(notes) or "core roles only"),
            "Close the meeting with a short summary. Review attendance: which "
            "roles were useful, which were not needed, and which bench roles "
            f"({', '.join(sorted(bench_ids))}) to call in at the next "
            f"{ctx.kind} meeting, with one sentence why. Also fill next_steps: "
            "short follow-ups (one line each, at most 4) that were actually "
            "discussed in this meeting, such as a level someone said to watch. "
            "Do not invent any; use an empty list if none were discussed. If "
            "anyone was absent, say in the summary who was missing and which "
            "judgements therefore lack their view.",
        ],
    )
    recovered, _ = await ask_structured(
        ctx, role_id, request, AttendanceReview, retry=False
    )
    review = recovered.value
    if review is None:
        logger.warning("attendance review failed: %s", recovered.error)
        summary = await speak(
            ctx,
            role_id,
            None,
            [results, "Close the meeting with a short summary."],
            key="close",
        )
        await _save_conclusion(ctx, summary, [], state)
        return {}
    roles = set(ctx.roles.ids())
    cleaned = review.model_copy(
        update={
            "useful": _known(review.useful, roles),
            "not_needed": _known(review.not_needed, roles),
            "next_invites": _known(review.next_invites, bench_ids),
            "next_steps": clean_steps(review.next_steps),
        }
    )
    # Saved before the closing speech: that event is what a resumed meeting
    # looks for, so a conclusion is never missing once it exists.
    await _save_conclusion(ctx, cleaned.summary, cleaned.next_steps, state)
    await ctx.store.save_attendance_review(
        ctx.meeting_id, ctx.kind, cleaned.model_dump(mode="json"), ctx.clock.now()
    )
    await ctx.events.append(
        ctx.meeting_id,
        role_id,
        EventType.SPEECH,
        {"text": cleaned.summary},
        key=event_key,
    )
    return {}


STAGE_RUNNERS = {
    StageKind.MANAGER_OPEN: run_manager_open,
    StageKind.ANALYSTS: run_analysts,
    StageKind.DEBATE: run_debate,
    StageKind.RESEARCH_MANAGER: run_research_manager,
    StageKind.TRADER: run_trader,
    StageKind.RISK_DEBATE: run_risk_debate,
    StageKind.PORTFOLIO_MANAGER: run_portfolio_manager,
    StageKind.MANAGER_REPORT: run_manager_report,
    StageKind.COUNTDOWN: run_countdown,
    StageKind.EXECUTION: run_execution,
    StageKind.MANAGER_FOLLOWUP: run_manager_followup,
    StageKind.MANAGER_CLOSE: run_manager_close,
}
