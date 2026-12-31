"""The weekly review of the core ETF's weight.

A rule compares SPY with its 200-day average and suggests a weight. Two roles
argue for more and for less, and the portfolio manager keeps the suggestion or
picks the middle weight with a reason. Code sizes the order and queues it for
the open. After a sharp fall an extra review may only cut or keep the weight.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from core.domain import Rating, Side
from core.settings import CoreEtfSettings
from mcp_servers.data.indicators import returns_pct, sma
from mcp_servers.data.models import Bars, Unavailable
from meeting.broker_gateway import AccountInfo, BrokerGatewayError
from meeting.config import StageConfig, StageKind
from meeting.context import MeetingContext
from meeting.events import SYSTEM, EventType
from meeting.execution import PreparedOrder
from meeting.llm import Usage
from meeting.stages import (
    STAGE_RUNNERS,
    MeetingState,
    _recover,  # pyright: ignore[reportPrivateUsage]
    _request,  # pyright: ignore[reportPrivateUsage]
    order_event,
    record_usage,
    speak,
    submit_order,
)
from meeting.store import CoreReview, QueuedOrderStatus
from sizing.orders import plan_order

logger = logging.getLogger(__name__)

BENCHMARK = "SPY"
AVERAGE_DAYS = 200
DROP_DAYS = 5
_BAR_DAYS = 220
_CENT = Decimal("0.01")
_ZERO = Decimal(0)


class BarSource(Protocol):
    async def bars(self, symbol: str, days: int) -> Bars | Unavailable: ...


class TrendUnavailable(Exception):
    """SPY's bars are missing or too short; nothing may be decided from them."""


@dataclass(frozen=True)
class MarketTrend:
    price_usd: Decimal
    average_usd: Decimal
    drop_return: Decimal
    """SPY's return over the last DROP_DAYS sessions; -0.07 is a 7% fall."""

    @property
    def gap(self) -> Decimal:
        return self.price_usd / self.average_usd - 1


class CoreDecision(BaseModel):
    choice: Literal["suggested", "middle"]
    """Keep the rule's weight, or take the middle one."""
    reason: str
    """One or two sentences; required for the middle weight."""


async def market_trend(source: BarSource) -> MarketTrend:
    answer = await source.bars(BENCHMARK, _BAR_DAYS)
    if isinstance(answer, Unavailable):
        raise TrendUnavailable(f"{BENCHMARK} bars unavailable: {answer.reason}")
    closes = [bar.close_usd for bar in answer.bars]
    average = sma(closes, AVERAGE_DAYS)
    drop = returns_pct(closes, DROP_DAYS)
    if average is None or average <= 0 or drop is None:
        raise TrendUnavailable(f"only {len(closes)} {BENCHMARK} bars")
    return MarketTrend(closes[-1], average, Decimal(str(drop)))


def review_due(
    last: CoreReview | None, today: date, trend: MarketTrend, core: CoreEtfSettings
) -> str | None:
    """Why a review is due today, or None. One a week, plus one after a sharp
    fall unless the last review already was such a one."""
    if last is None or last.day.isocalendar()[:2] != today.isocalendar()[:2]:
        return "first meeting of the week"
    if is_sharp_fall(trend, core) and not last.reduce_only:
        return f"{BENCHMARK} fell {-trend.drop_return:.1%} in {DROP_DAYS} sessions"
    return None


def is_sharp_fall(trend: MarketTrend, core: CoreEtfSettings) -> bool:
    return trend.drop_return <= -core.drop_pct


def suggested_weight(
    trend: MarketTrend, current: Decimal, core: CoreEtfSettings
) -> Decimal:
    """The rule's weight. ``current`` is the last target, 0 before the first."""
    if trend.gap > core.band_pct:
        wanted = core.strong_weight_pct
    elif trend.gap < -core.band_pct:
        wanted = core.weak_weight_pct
    else:
        wanted = current or core.weak_weight_pct
    return min(wanted, current) if is_sharp_fall(trend, core) else wanted


def may_choose_middle(
    suggested: Decimal, current: Decimal, trend: MarketTrend, core: CoreEtfSettings
) -> bool:
    if suggested == core.middle_weight_pct:
        return False
    return not is_sharp_fall(trend, core) or core.middle_weight_pct <= current


def core_order(
    target: Decimal,
    account: AccountInfo,
    quote_usd: Decimal,
    ctx: MeetingContext,
    *,
    target_changed: bool,
) -> PreparedOrder | None:
    """The order that moves the core ETF to ``target``. An unchanged target only
    trades once the weight drifted by ``drift_pct``."""
    core = ctx.universe.core
    equity_usd = account.effective_equity_usd
    held = account.position(core.symbol)
    qty = _ZERO if held is None else held.qty
    if equity_usd <= 0:
        return None
    off = abs(qty * quote_usd / equity_usd - target)
    if not target_changed and off < core.drift_pct:
        return None
    plan = plan_order(
        current_qty=qty,
        price_usd=quote_usd,
        avg_cost_usd=None,  # the no-adding-to-losers rule is for stocks
        target_weight_pct=target,
        equity_usd=equity_usd,
        risk=ctx.risk,
        allow_fractional_shares=ctx.allow_fractional_shares,
    )
    if plan is None:
        return None
    return PreparedOrder(
        symbol=core.symbol,
        side=plan.side,
        qty=plan.qty,
        limit_price_usd=quote_usd.quantize(_CENT),
        rating=Rating.OVERWEIGHT if plan.side is Side.BUY else Rating.UNDERWEIGHT,
    )


async def _facts(ctx: MeetingContext, trend: MarketTrend, current: Decimal) -> str:
    core = ctx.universe.core
    breadth = await ctx.market.breadth() if ctx.market is not None else None
    score = getattr(breadth, "score", None)
    return (
        f"Weekly review of the core ETF {core.symbol} (S&P 500). It keeps part of "
        "the account in the broad market beside the stocks; it is not a single-stock "
        "trade, so entry plans, catalysts and reward-to-risk rules do not apply.\n"
        f"{BENCHMARK} {trend.price_usd:.2f}, {trend.gap:+.1%} against its "
        f"{AVERAGE_DAYS}-day average {trend.average_usd:.2f}; last {DROP_DAYS} "
        f"sessions {trend.drop_return:+.1%}. Market breadth: "
        f"{'unavailable' if score is None else f'{score:.1f} / 100'}.\n"
        f"Target so far: {f'{current:.0%}' if current else 'none yet'}."
    )


async def _choose(
    ctx: MeetingContext, role_id: str, messages: list[str]
) -> CoreDecision | None:
    request = await _request(ctx, role_id, ctx.universe.core.symbol, messages)

    async def attempt(model: str | None) -> tuple[CoreDecision, Usage]:
        call = request if model is None else request.model_copy(update={"model": model})
        async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
            return await ctx.llm.structured(call, CoreDecision)

    recovered, _ = await _recover(ctx, role_id, request.model, attempt)
    if recovered.value is None:
        logger.warning("core ETF review: no answer: %s", recovered.error)
        return None
    decision, usage = recovered.value
    await record_usage(ctx, role_id, usage)
    return decision


async def _discuss(
    ctx: MeetingContext,
    stage: StageConfig,
    state: MeetingState,
    facts: str,
    suggested: Decimal,
) -> tuple[Decimal, str]:
    """One round for and against, then the choice. Without a usable answer the
    rule's weight stands."""
    core = ctx.universe.core
    more, less, decider = stage.roles
    middle = core.middle_weight_pct
    ask = (
        f"The rule suggests {suggested:.0%} of equity; the meeting may choose "
        f"{middle:.0%} instead. "
    )
    notes = [f"User note: {note}" for note in state["notes"]]
    said: list[str] = []
    for role_id, side in ((more, "higher"), (less, "lower")):
        text = await speak(
            ctx,
            role_id,
            core.symbol,
            [
                facts,
                *said,
                *notes,
                ask + f"Argue in at most 80 words for the {side} of the two weights.",
            ],
            key=f"core-{side}",
        )
        if text:
            said.append(f"{role_id}: {text}")
    decision = await _choose(
        ctx,
        decider,
        [
            facts,
            *said,
            *notes,
            ask + "Choose. There is no trader decision here, so the rule on only "
            "being more conservative does not apply. Take the middle weight only "
            "for a concrete reason the rule cannot see.",
        ],
    )
    if decision is None:
        return suggested, "No usable answer; the rule's weight stands."
    reason = decision.reason.strip()
    if decision.choice == "middle" and reason:
        return middle, reason
    return suggested, reason


async def _failed(ctx: MeetingContext, message: str) -> dict[str, Any]:
    """Nothing is saved, so the next pre-market meeting tries again."""
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {"message": f"core ETF review skipped: {message}"},
        symbol=ctx.universe.core.symbol,
        key=ctx.key("core-error"),
    )
    return {}


async def _skip(ctx: MeetingContext) -> dict[str, Any]:
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.STATUS,
        {"stage": StageKind.CORE_ETF.value, "roles": [], "skipped": True},
        key=ctx.key("core-skipped"),
    )
    return {}


async def _decided(
    ctx: MeetingContext,
    stage: StageConfig,
    state: MeetingState,
    trend: MarketTrend,
    current: Decimal,
) -> tuple[Decimal, Decimal, str]:
    """(suggested, target, reason), reused when a crashed meeting runs again."""
    core = ctx.universe.core
    decider = stage.roles[-1]
    key = ctx.key("core-decision")
    earlier = await ctx.store.event_by_key(ctx.meeting_id, key)
    if earlier is not None:
        content = earlier.content
        return (
            Decimal(content["suggested_pct"]),
            Decimal(content["target_pct"]),
            str(content["reason"]),
        )
    suggested = suggested_weight(trend, current, core)
    target, reason = suggested, "Only one weight is open today."
    if may_choose_middle(suggested, current, trend, core):
        facts = await _facts(ctx, trend, current)
        target, reason = await _discuss(ctx, stage, state, facts, suggested)
    await ctx.events.append(
        ctx.meeting_id,
        decider,
        EventType.SPEECH,
        {
            "text": f"{core.symbol} {target:.0%} (rule {suggested:.0%}). {reason}",
            "suggested_pct": str(suggested),
            "target_pct": str(target),
            "reason": reason,
        },
        symbol=core.symbol,
        key=key,
    )
    return suggested, target, reason


async def _was_cancelled(ctx: MeetingContext, last: CoreReview) -> bool:
    """The user (or a gap at the open) called off the last review's order; it is
    not sent again before the next review."""
    return any(
        order.symbol == ctx.universe.core.symbol
        and order.status is QueuedOrderStatus.CANCELLED
        for order in await ctx.store.queued_orders(last.meeting_id)
    )


async def run_core_etf(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    core = ctx.universe.core
    if not core.enabled or ctx.market is None:
        return await _skip(ctx)
    today = ctx.calendar.ny_date(ctx.clock.now())
    try:
        trend = await market_trend(ctx.market)
    except Exception as error:
        logger.warning("core ETF review: %s", error)
        return await _failed(ctx, str(error))
    last = await ctx.store.latest_core_review()
    if last is not None and last.meeting_id == ctx.meeting_id:
        return {}  # this meeting was resumed after the review was done
    current = _ZERO if last is None else last.target_pct
    is_due = review_due(last, today, trend, core) is not None
    if is_due:
        suggested, target, reason = await _decided(ctx, stage, state, trend, current)
    elif last is None or await _was_cancelled(ctx, last):
        return await _skip(ctx)
    else:
        suggested, target, reason = current, current, ""
    try:
        quote_usd = await ctx.trading.get_quote(core.symbol)
        if quote_usd is None:
            return await _failed(ctx, f"no quote for {core.symbol}")
        account = await ctx.trading.get_account()
        order = core_order(
            target, account, quote_usd, ctx, target_changed=target != current
        )
        if order is not None and order.side is Side.BUY and is_sharp_fall(trend, core):
            order = None  # after a sharp fall it is only ever cut
        if order is None and not is_due:
            return await _skip(ctx)
        result = await ctx.store.event_by_key(ctx.meeting_id, ctx.key("order"))
        if result is not None:
            outcome = result.content
        elif order is None:
            outcome = await order_event(
                ctx, core.symbol, {"status": "none", "reason": "no trade"}
            )
        else:
            outcome = await submit_order(ctx, order, {})
    except BrokerGatewayError as error:
        return await _failed(ctx, f"broker unavailable: {error}")
    if is_due:
        await ctx.store.save_core_review(
            CoreReview(
                meeting_id=ctx.meeting_id,
                day=today,
                reduce_only=is_sharp_fall(trend, core),
                suggested_pct=suggested,
                target_pct=target,
                reason=reason,
                benchmark_usd=trend.price_usd,
                average_usd=trend.average_usd,
            ),
            ctx.clock.now(),
        )
    work = {
        "core": True,
        "final": {
            "symbol": core.symbol,
            "rating": (order.rating if order is not None else Rating.HOLD).value,
            "target_weight_pct": str(target),
            "rationale": reason or "Back to its target after drifting.",
            "confidence": "1",
        },
        "order": outcome,
    }
    return {"work": {**state["work"], core.symbol: work}}


STAGE_RUNNERS[StageKind.CORE_ETF] = run_core_etf
