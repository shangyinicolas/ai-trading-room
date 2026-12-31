"""Build a meeting's LangGraph from its configured stages.

Meeting-level stages run once; per-symbol stages run in a loop over the symbols.
Meeting-level stages right after the opening (the list review) may set the
symbols; with none, the meeting goes straight to its close.
Every node starts with the inbox checkpoint, which configuration cannot remove.
"""

import itertools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from langgraph.graph import END, START, StateGraph

import meeting.core_etf
import meeting.list_review  # noqa: F401  (registers the list_review stage)
from core.clock import Clock
from core.domain import Side
from meeting.attendance import call_in
from meeting.attendance_rules import bench
from meeting.broker_gateway import BrokerGateway, McpBrokerGateway, OrderOutcome
from meeting.config import BENCH_STAGES, StageConfig, StageKind
from meeting.context import MeetingContext
from meeting.events import EventLog, EventType
from meeting.execution import PreparedOrder, send_order
from meeting.inbox_handling import inbox_checkpoint
from meeting.list_review import run_list_round
from meeting.stages import (
    EXECUTION,
    STAGE_RUNNERS,
    MeetingState,
    current_symbol,
)
from meeting.store import MeetingStore, QueuedOrder, QueuedOrderStatus
from sizing.orders import FRACTIONAL_STEP, WHOLE_STEP

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")

type Node = Callable[[MeetingState], Awaitable[dict[str, Any]]]


def initial_state(meeting_id: str, symbols: list[str]) -> MeetingState:
    return MeetingState(
        meeting_id=meeting_id,
        symbols=list(symbols),
        symbol_index=0,
        work={},
        notes=[],
    )


def _merge(state: MeetingState, update: dict[str, Any]) -> MeetingState:
    merged: dict[str, Any] = {**state, **update}
    return MeetingState(**merged)  # type: ignore[typeddict-item]


def _node(ctx: MeetingContext, stage: StageConfig, name: str) -> Node:
    runner = STAGE_RUNNERS[stage.kind]

    async def run(state: MeetingState) -> dict[str, Any]:
        ctx.scope = f"{name}#{state['symbol_index']}"
        inbox_update = await inbox_checkpoint(ctx, state)
        state = _merge(state, inbox_update)
        symbol = None if stage.kind.is_meeting_level else current_symbol(state)
        running = stage
        if stage.kind in BENCH_STAGES and bench(stage, ctx.attendance.core):
            attending = await call_in(ctx, stage, state)
            if not attending:
                await ctx.events.append(
                    ctx.meeting_id,
                    "system",
                    EventType.STATUS,
                    {"stage": stage.kind.value, "roles": [], "skipped": True},
                    symbol=symbol,
                    key=ctx.key("status"),
                )
                return inbox_update
            running = stage.model_copy(update={"roles": attending})
        await ctx.events.append(
            ctx.meeting_id,
            running.roles[0] if running.roles else "system",
            EventType.STATUS,
            {"stage": running.kind.value, "roles": list(running.roles)},
            symbol=symbol,
            key=ctx.key("status"),
        )
        stage_update = await runner(ctx, running, state)
        return {**inbox_update, **stage_update}

    return run


async def _advance(state: MeetingState) -> dict[str, Any]:
    return {"symbol_index": state["symbol_index"] + 1}


def _round_node(ctx: MeetingContext, review: StageConfig) -> Node:
    """Between rounds: while nothing has been opened, choose more symbols."""

    async def run(state: MeetingState) -> dict[str, Any]:
        ctx.scope = f"next_round#{state['symbol_index']}"
        inbox_update = await inbox_checkpoint(ctx, state)
        state = _merge(state, inbox_update)
        update = await run_list_round(ctx, review.roles[0], state)
        return {**inbox_update, **update}

    return run


def build_meeting_graph(ctx: MeetingContext) -> StateGraph[MeetingState]:
    """Uncompiled graph for ``ctx.kind_config``; compile it with a checkpointer."""
    stages = ctx.kind_config.stages
    closing = [s for s in stages if s.kind is StageKind.MANAGER_CLOSE]
    opening = [
        s
        for s in stages
        if s.kind.is_meeting_level and s.kind is not StageKind.MANAGER_CLOSE
    ]
    per_symbol = [s for s in stages if not s.kind.is_meeting_level]

    graph: StateGraph[MeetingState] = StateGraph(MeetingState)
    names: list[str] = []
    for position, stage in enumerate(stages):
        name = f"{position:02d}_{stage.kind.value}"
        graph.add_node(name, _node(ctx, stage, name))  # type: ignore[call-overload]
        names.append(name)
    by_stage = dict(zip(stages, names, strict=True))
    loop_names = [by_stage[s] for s in per_symbol]
    open_names = [by_stage[s] for s in opening]
    close_name = by_stage[closing[0]] if closing else None
    finish = close_name or END

    graph.add_node("advance_symbol", _advance)  # type: ignore[call-overload]
    for before, after in itertools.pairwise(open_names):
        graph.add_edge(before, after)
    targets = [loop_names[0], finish] if loop_names else [finish]

    def enter(state: MeetingState) -> str:
        return loop_names[0] if loop_names and state["symbols"] else finish

    if open_names:
        graph.add_edge(START, open_names[0])
        graph.add_conditional_edges(open_names[-1], enter, targets)
    else:
        graph.add_conditional_edges(START, enter, targets)
    for before, after in itertools.pairwise(loop_names):
        graph.add_edge(before, after)
    if loop_names:
        last = loop_names[-1]

        review = next((s for s in stages if s.kind is StageKind.LIST_REVIEW), None)
        rounds = review is not None and ctx.kind_config.max_list_rounds > 1
        after_symbols = "next_round" if rounds else finish

        def route(state: MeetingState) -> str:
            more = state["symbol_index"] + 1 < len(state["symbols"])
            return "advance_symbol" if more else after_symbols

        graph.add_conditional_edges(last, route, ["advance_symbol", after_symbols])
        if rounds and review is not None:
            graph.add_node("next_round", _round_node(ctx, review))  # type: ignore[call-overload]

            def after_round(state: MeetingState) -> str:
                more = state["symbol_index"] + 1 < len(state["symbols"])
                return "advance_symbol" if more else finish

            graph.add_conditional_edges(
                "next_round", after_round, ["advance_symbol", finish]
            )
        graph.add_edge("advance_symbol", loop_names[0])
    if close_name:
        graph.add_edge(close_name, END)
    return graph


type QuoteReady = Callable[[str], Awaitable[bool]]
"""Whether a symbol's quote is recent enough to send an order on."""


def quote_ready_check(
    trading: McpBrokerGateway, clock: Clock, max_age_s: int
) -> QuoteReady:
    """Ready below 80% of the broker's own age limit, so the quote does not
    expire between this check and the broker's."""
    limit = timedelta(seconds=max_age_s * 0.8)

    async def ready(symbol: str) -> bool:
        as_of = await trading.quote_as_of(symbol)
        return as_of is not None and clock.now() - as_of <= limit

    return ready


async def _is_ready(quote_ready: QuoteReady, symbol: str) -> bool:
    try:
        return await quote_ready(symbol)
    except Exception as error:
        logger.warning("quote check for %s failed: %s", symbol, error)
        return False


async def release_queued_orders(
    store: MeetingStore,
    events: EventLog,
    trading: BrokerGateway,
    meeting_id: str,
    *,
    reprice_max_gap_pct: Decimal | None = None,
    quote_ready: QuoteReady | None = None,
) -> list[OrderOutcome]:
    """Send a pre-market meeting's queued orders; called at the open.

    With ``reprice_max_gap_pct`` each limit moves to the current quote read when
    the release runs, a little after the open rather than the opening print
    itself: the pre-market limit came from the previous
    close, so any gap beyond the hard deviation cap would be refused. Buys and
    sells keep their quantity; a buy that gaps up costs at most
    ``reprice_max_gap_pct`` more, and the event records the extra money. If the
    broker refuses that buy (it was sized at a cap), it is retried once with the
    quantity the original money buys, rounded down, when that is above zero.
    A buy that gaps more than ``reprice_max_gap_pct`` is a different market from
    the one the meeting discussed, so it is cancelled instead of chased; a sell
    is always sent at the quote, still through hard risk.
    A failed quote read cancels the order, so it never stays claimed; a missing
    quote sends the queued limit unchanged and the event says so.

    With ``quote_ready``, an order whose symbol has no recent quote yet stays
    queued for a later call: in the first seconds after the open the latest quote
    can still be yesterday's close, which the broker refuses.
    """
    outcomes = await resolve_stuck_sends(store, events, trading, meeting_id)
    for queued in await store.queued_orders(meeting_id):
        if queued.status is not QueuedOrderStatus.QUEUED:
            continue
        if quote_ready is not None and not await _is_ready(quote_ready, queued.symbol):
            logger.info("%s waits for a fresh quote", queued.symbol)
            continue
        if not await store.claim_queued_order(queued.queue_id):
            continue  # cancelled or claimed by another release meanwhile
        plan = _Repriced(queued.qty, queued.limit_price_usd, {})
        if reprice_max_gap_pct is not None:
            try:
                quote = await trading.get_quote(queued.symbol)
            except Exception as error:
                logger.warning(
                    "quote for %s failed at release: %s", queued.symbol, error
                )
                await _cancel_release(
                    store,
                    events,
                    meeting_id,
                    queued,
                    f"could not read a quote at release ({error}); "
                    "cancelled rather than sent at the pre-market limit",
                )
                continue
            repriced = _reprice(queued, quote, reprice_max_gap_pct)
            if isinstance(repriced, str):
                await _cancel_release(store, events, meeting_id, queued, repriced)
                continue
            plan = repriced
        try:
            outcome = await _send_release(
                trading, queued, plan.qty, plan.limit_price_usd
            )
        except Exception as error:
            logger.warning("release of %s failed: %s", queued.symbol, error)
            outcomes.append(
                await _settle_failed_send(store, events, trading, queued, error)
            )
            continue
        if outcome.status == "rejected" and plan.fallback_qty is not None:
            # A refused order never reached the market, so one smaller retry
            # is safe; the broker's risk checks run again on it.
            plan.notes["first_try_rejected"] = "; ".join(outcome.reasons)
            plan.notes["requantified_from"] = str(plan.qty)
            # Rounded down from the original money, so it costs nothing extra.
            plan.notes["extra_cost_usd"] = "0.00"
            try:
                outcome = await _send_release(
                    trading, queued, plan.fallback_qty, plan.limit_price_usd
                )
            except Exception as error:
                logger.warning("release retry of %s failed: %s", queued.symbol, error)
                outcomes.append(
                    await _settle_failed_send(store, events, trading, queued, error)
                )
                continue
        await store.set_queued_order_status(
            queued.queue_id,
            QueuedOrderStatus.REJECTED
            if outcome.status == "rejected"
            else QueuedOrderStatus.SENT,
        )
        await events.append(
            meeting_id,
            EXECUTION,
            EventType.ORDER_STATUS,
            {
                "status": outcome.status,
                "order_id": outcome.order_id,
                "reasons": list(outcome.reasons),
                "limit_price_usd": str(plan.limit_price_usd),
                **plan.notes,
            },
            symbol=queued.symbol,
            decision_id=queued.decision_id,
            key=f"release/{queued.queue_id}",
        )
        outcomes.append(outcome)
    return outcomes


_BROKER_TO_QUEUED = {
    "rejected": QueuedOrderStatus.REJECTED,
    "uncertain": QueuedOrderStatus.UNCERTAIN,
}
"""A found order is SENT only when the broker took it; a refused one is
REJECTED, and one the broker itself cannot confirm stays UNCERTAIN (pushed)."""


async def resolve_stuck_sends(
    store: MeetingStore, events: EventLog, trading: BrokerGateway, meeting_id: str
) -> list[OrderOutcome]:
    """Settle a meeting's queued orders a crash left in SENDING; never re-sends.

    Called at the start of every release: the order is looked up at
    the broker by its decision id instead.
    """
    outcomes: list[OrderOutcome] = []
    for queued in await store.queued_orders(meeting_id):
        if queued.status is not QueuedOrderStatus.SENDING:
            continue
        outcomes.append(
            await _settle_failed_send(
                store, events, trading, queued, "left sending by an earlier run"
            )
        )
    return outcomes


async def _settle_failed_send(
    store: MeetingStore,
    events: EventLog,
    trading: BrokerGateway,
    queued: QueuedOrder,
    error: Exception | str,
) -> OrderOutcome:
    """After a send that may or may not have reached the broker: ask the broker.

    Never trade twice: an order the broker has is recorded as sent,
    one it does not have is failed, and when the broker cannot be asked the
    order stays uncertain for the user to check. Nothing is re-sent.
    """
    found: dict[str, Any] | None = None
    try:
        matching = [
            order
            for order in await trading.get_orders()
            if str(order.get("decision_id", "")).split("#")[0] == queued.decision_id
        ]
        # The newest is the send that just failed; an earlier one may be a
        # refused first try (final review I1).
        found = matching[-1] if matching else None
    except Exception as lookup_error:
        logger.warning("order lookup for %s failed: %s", queued.symbol, lookup_error)
        status, row, order_id = "uncertain", QueuedOrderStatus.UNCERTAIN, None
    else:
        if found is None:
            status, row, order_id = "failed", QueuedOrderStatus.FAILED, None
        else:
            status = str(found.get("status", "submitted"))
            row, order_id = (
                _BROKER_TO_QUEUED.get(status, QueuedOrderStatus.SENT),
                str(found.get("order_id")),
            )
    await store.set_queued_order_status(queued.queue_id, row)
    reason = f"send failed: {error}"
    outcome = OrderOutcome(order_id, status, (reason,))
    await events.append(
        queued.meeting_id,
        EXECUTION,
        EventType.ORDER_STATUS,
        {
            "status": status,
            "order_id": order_id,
            "reasons": [reason],
            "limit_price_usd": str(queued.limit_price_usd),
            "not_resent": "orders are never sent twice; check before re-running",
        },
        symbol=queued.symbol,
        decision_id=queued.decision_id,
        key=f"release/{queued.queue_id}",
    )
    return outcome


async def _send_release(
    trading: BrokerGateway, queued: QueuedOrder, qty: Decimal, limit: Decimal
) -> OrderOutcome:
    return await send_order(
        trading,
        queued.decision_id,
        PreparedOrder(
            symbol=queued.symbol,
            side=queued.side,
            qty=qty,
            limit_price_usd=limit,
            rating=queued.rating,
        ),
    )


@dataclass(frozen=True)
class _Repriced:
    qty: Decimal
    limit_price_usd: Decimal
    notes: dict[str, str]
    """Extra fields for the release event: what changed, or why nothing did."""
    fallback_qty: Decimal | None = None
    """A buy that gapped up: the same-money quantity to retry with if the broker
    refuses the original quantity (it was sized at a cap)."""


def _reprice(
    queued: QueuedOrder, quote: Decimal | None, max_gap_pct: Decimal
) -> _Repriced | str:
    """The order to send at the open, or why it is cancelled instead."""
    old_limit = queued.limit_price_usd
    if quote is None:
        return _Repriced(
            queued.qty,
            old_limit,
            {"reprice_skipped": "no quote at release; sent at the pre-market limit"},
        )
    if old_limit <= 0:
        return _Repriced(
            queued.qty,
            old_limit,
            {"reprice_skipped": f"pre-market limit {old_limit} is not positive"},
        )
    gap = quote / old_limit - 1
    notes: dict[str, str] = {}
    if abs(gap) > max_gap_pct:
        if queued.side is Side.BUY:
            return (
                f"quote at release is {gap * 100:+.1f}% from the pre-market limit; "
                "not chasing"
            )
        # A sell has nothing to chase; cancelling it on a gap down
        # would keep a position the meeting decided to leave.
        notes["gap_pct"] = f"{gap * 100:+.1f}"
    limit = quote.quantize(_CENT)
    if limit != old_limit:
        notes["repriced_from_usd"] = str(old_limit)
    if queued.side is Side.BUY and limit > old_limit:
        # Same shares: the gap cap above bounds the extra money.
        notes["extra_cost_usd"] = str(
            ((limit - old_limit) * queued.qty).quantize(_CENT)
        )
        whole = queued.qty == queued.qty.to_integral_value()
        step = WHOLE_STEP if whole else FRACTIONAL_STEP
        same_money = (queued.qty * old_limit / limit).quantize(step, ROUND_DOWN)
        if 0 < same_money < queued.qty:
            return _Repriced(queued.qty, limit, notes, same_money)
    return _Repriced(queued.qty, limit, notes)


async def _cancel_release(
    store: MeetingStore,
    events: EventLog,
    meeting_id: str,
    queued: QueuedOrder,
    reason: str,
) -> None:
    await store.set_queued_order_status(queued.queue_id, QueuedOrderStatus.CANCELLED)
    await events.append(
        meeting_id,
        EXECUTION,
        EventType.ORDER_STATUS,
        {"status": "cancelled", "reasons": [reason]},
        symbol=queued.symbol,
        decision_id=queued.decision_id,
        key=f"release/{queued.queue_id}",
    )
