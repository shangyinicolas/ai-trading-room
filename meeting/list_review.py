"""The pre-market list review.

The research manager looks at the consideration list against today's market,
adds or removes a few symbols and picks the ones worth a full analysis. Code
checks every entry: additions only from the eligible pool, at most three adds
and three removes, three to five picks, and every holding is analysed anyway.
"""

import asyncio
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from core.domain import Rating
from mcp_servers.data.indicators import atr, returns_pct, rsi, sma
from mcp_servers.data.models import Bars, Unavailable
from meeting.broker_gateway import BrokerGatewayError
from meeting.config import StageConfig, StageKind
from meeting.context import MeetingContext
from meeting.entry_plan import entry_plan
from meeting.events import SYSTEM, EventType
from meeting.grounding import tool_results_text
from meeting.llm import Usage
from meeting.prompts import list_review_prompt
from meeting.stages import (
    STAGE_RUNNERS,
    MeetingState,
    _gather,  # pyright: ignore[reportPrivateUsage]
    _recover,  # pyright: ignore[reportPrivateUsage]
    _request,  # pyright: ignore[reportPrivateUsage]
    _role_tools,  # pyright: ignore[reportPrivateUsage]
    final_decision,
    record_tool_outcomes,
    record_usage,
)
from meeting.status_card import meeting_card
from meeting.store import MeetingStatus
from universe.consideration import ListAction, current_list

MAX_ADDS = 3
MAX_REMOVES = 3
MIN_PICKS = 3
MAX_PICKS = 5


class ListItem(BaseModel):
    symbol: str
    reason: str


class ListReview(BaseModel):
    adds: list[ListItem]
    removes: list[ListItem]
    picks: list[ListItem]


@dataclass(frozen=True)
class ReviewOutcome:
    adds: tuple[ListItem, ...]
    removes: tuple[ListItem, ...]
    picks: tuple[ListItem, ...]
    dropped: tuple[tuple[ListItem, str], ...]
    """Entries the code refused, with the reason."""
    symbols: tuple[str, ...]
    """Today's full-analysis symbols: holdings first, then the picks."""


def _clean(item: ListItem) -> ListItem:
    return ListItem(symbol=item.symbol.strip().upper(), reason=item.reason.strip())


def apply_review(
    review: ListReview,
    current: Sequence[str],
    pool: Collection[str],
    held: Sequence[str],
) -> ReviewOutcome:
    dropped: list[tuple[ListItem, str]] = []
    listed = list(current)

    removes: list[ListItem] = []
    for item in map(_clean, review.removes):
        if item.symbol not in listed:
            dropped.append((item, "not on the list"))
        elif len(removes) >= MAX_REMOVES:
            dropped.append((item, f"over the limit of {MAX_REMOVES}"))
        else:
            removes.append(item)
            listed.remove(item.symbol)

    adds: list[ListItem] = []
    for item in map(_clean, review.adds):
        if item.symbol not in pool:
            dropped.append((item, "not in pool"))
        elif item.symbol in listed:
            dropped.append((item, "already listed"))
        elif len(adds) >= MAX_ADDS:
            dropped.append((item, f"over the limit of {MAX_ADDS}"))
        else:
            adds.append(item)
            listed.append(item.symbol)

    picks: list[ListItem] = []
    for item in map(_clean, review.picks):
        if item.symbol not in listed:
            dropped.append((item, "not on the list"))
        elif item.symbol not in pool and item.symbol not in held:
            dropped.append((item, "not in pool"))
        elif any(p.symbol == item.symbol for p in picks):
            continue
        elif len(picks) >= MAX_PICKS:
            dropped.append((item, f"over the limit of {MAX_PICKS}"))
        else:
            picks.append(item)
    for symbol in listed:
        if len(picks) >= MIN_PICKS:
            break
        if symbol not in pool:
            continue
        if all(p.symbol != symbol for p in picks):
            picks.append(ListItem(symbol=symbol, reason="filled from the list order"))

    symbols = tuple(dict.fromkeys([*held, *(p.symbol for p in picks)]))
    return ReviewOutcome(
        tuple(adds), tuple(removes), tuple(picks), tuple(dropped), symbols
    )


def _items(items: Sequence[ListItem]) -> list[dict[str, str]]:
    return [item.model_dump() for item in items]


def _event_content(outcome: ReviewOutcome) -> dict[str, Any]:
    return {
        "adds": _items(outcome.adds),
        "removes": _items(outcome.removes),
        "picks": _items(outcome.picks),
        "dropped": [{**item.model_dump(), "why": why} for item, why in outcome.dropped],
        "symbols": list(outcome.symbols),
    }


async def _market_lines(ctx: MeetingContext) -> list[str]:
    if ctx.market is None:
        return ["Market breadth and sector strength: unavailable."]
    from universe.seed import sector_strength

    breadth, strength = await asyncio.gather(
        ctx.market.breadth(), sector_strength(ctx.universe, ctx.market)
    )
    score = getattr(breadth, "score", None)
    lines = [
        f"Market breadth: {score:.1f} / 100."
        if score is not None
        else "Market breadth: unavailable."
    ]
    if strength:
        basis = "minus SPY's" if strength[0].versus_spy else "(SPY had no data)"
        lines.append(
            f"Sector ETFs by {ctx.universe.seed.return_days}-day return {basis}: "
            + ", ".join(f"{s.symbol} {s.excess * 100:+.1f}%" for s in strength)
        )
    return lines


_ENTRY_DAYS = 120
_HIGH_DAYS = 20


def _gap(price: Decimal, level: Decimal | None) -> str:
    if level is None or level == 0:
        return "n/a"
    return f"{(price / level - 1) * 100:+.1f}%"


def entry_line(symbol: str, bars: Bars | Unavailable) -> str:
    """One symbol's entry position, computed from daily bars: where the price
    stands against its averages, how far it ran, and the room to its recent
    high (a stand-in for the nearest resistance)."""
    if isinstance(bars, Unavailable) or not bars.bars:
        return f"- {symbol}: no price data"
    closes = [bar.close_usd for bar in bars.bars]
    price = closes[-1]
    recent = bars.bars[-_HIGH_DAYS:]
    high = max(bar.high_usd for bar in recent)
    ret = returns_pct(closes, 20)
    rsi_14 = rsi(closes, 14)
    atr_14 = atr(bars.bars, 14)
    plan = entry_plan(bars)
    plan_text = "n/a" if plan is None else plan.line()
    return (
        f"- {symbol}: price {price:.2f}; vs SMA20 {_gap(price, sma(closes, 20))}, "
        f"vs SMA50 {_gap(price, sma(closes, 50))}; 20d return "
        f"{'n/a' if ret is None else f'{ret * 100:+.1f}%'}; RSI "
        f"{'n/a' if rsi_14 is None else f'{rsi_14:.0f}'}; room to {_HIGH_DAYS}d high "
        f"{_gap(high, price)}; ATR "
        f"{'n/a' if atr_14 is None else f'{atr_14 / price * 100:.1f}%'} of price; "
        f"entry plan: {plan_text}"
    )


async def _entry_lines(ctx: MeetingContext, symbols: Sequence[str]) -> list[str]:
    """Entry-position facts for every listed symbol, so the review need not
    fetch them one by one (and cannot skip them). Empty without market data."""
    market = ctx.market
    if market is None or not symbols:
        return []
    try:
        answers = await asyncio.gather(
            *(market.bars(symbol, _ENTRY_DAYS) for symbol in symbols)
        )
    except Exception:
        return ["Entry position: unavailable."]
    return [
        "Entry position of each listed symbol (computed from daily bars). The entry "
        "plan is the one the trader will be given: stop below the pullback low, "
        "target at the 20-day high:",
        *(entry_line(s, a) for s, a in zip(symbols, answers, strict=True)),
    ]


HISTORY_MEETINGS = 5
MIN_REFUSALS = 2


def refusal_lines(
    history: Sequence[Sequence[tuple[str, str, str]]], listed: Collection[str]
) -> list[str]:
    """Listed symbols refused in at least MIN_REFUSALS of the recent meetings.

    ``history`` is one list per meeting, newest first, of (symbol, rating,
    rationale). Only symbols still on the list are named; the newest reason is
    quoted, shortened."""
    counts: dict[str, int] = {}
    latest: dict[str, str] = {}
    for meeting in history:
        for symbol, rating, rationale in meeting:
            if symbol not in listed or rating in {r.value for r in _OPENING_RATINGS}:
                continue
            counts[symbol] = counts.get(symbol, 0) + 1
            latest.setdefault(symbol, rationale)
    lines = [
        f"- {symbol}: refused in {n} of the last {len(history)} meetings; "
        f"latest: {latest[symbol][:160]}"
        for symbol, n in sorted(counts.items(), key=lambda item: -item[1])
        if n >= MIN_REFUSALS
    ]
    if not lines:
        return []
    return [
        "Listed symbols the meetings keep refusing. Removing one that no longer "
        "fits is allowed (it counts toward the removal limit):",
        *lines,
    ]


async def _refusal_history(ctx: MeetingContext, listed: Collection[str]) -> list[str]:
    """Recent refusals from earlier meetings of this kind; empty on any failure."""
    try:
        records = await ctx.store.list_meetings(
            limit=HISTORY_MEETINGS + 1, status=MeetingStatus.FINISHED
        )
        history: list[list[tuple[str, str, str]]] = []
        for record in records:
            if record.meeting_id == ctx.meeting_id or record.kind != ctx.kind:
                continue
            decisions = await ctx.store.meeting_decisions(record.meeting_id)
            history.append(
                [
                    (symbol, str(c.get("rating", "")), str(c.get("rationale", "")))
                    for symbol, c in decisions
                ]
            )
        return refusal_lines(history[:HISTORY_MEETINGS], listed)
    except Exception:
        return []


async def _messages(
    ctx: MeetingContext, current: Sequence[tuple[str, str]], held: Sequence[str]
) -> list[str]:
    prompt = await list_review_prompt(ctx)
    listed = {symbol for symbol, _ in current}
    others = []
    for symbol in ctx.universe.pick_pool():
        if symbol in listed:
            continue
        sector = ctx.universe.sector_of(symbol)
        group = sector or ctx.universe.etfs[symbol].group
        others.append(f"{symbol} ({group})")
    return [
        prompt,
        "Current list: " + ", ".join(symbol for symbol, _ in current),
        "Why each is listed:\n"
        + "\n".join(f"- {symbol}: {reason}" for symbol, reason in current),
        "Eligible pool not on the list: " + ", ".join(others),
        "Holdings (always analysed): " + (", ".join(held) or "none"),
        *await _market_lines(ctx),
        *await meeting_card(ctx),
        *await _entry_lines(ctx, [symbol for symbol, _ in current]),
        *await _refusal_history(ctx, listed),
        *ctx.briefing_lines,
    ]


async def _review(
    ctx: MeetingContext, role_id: str, messages: list[str]
) -> ListReview | None:
    request = await _request(ctx, role_id, None, messages)
    role_tools = _role_tools(ctx, role_id, "list-review")
    if await role_tools.specs():
        _, usage, outcomes = await _gather(ctx, request, role_tools)
        if usage is not None:
            await record_usage(ctx, role_id, usage)
        await record_tool_outcomes(
            ctx, role_id, None, ctx.key("list-review-data"), outcomes
        )
        if outcomes:
            request = request.model_copy(
                update={
                    "messages": [
                        *request.messages,
                        "Data you fetched:\n" + tool_results_text(outcomes),
                    ]
                }
            )

    async def attempt(model: str | None) -> tuple[ListReview, Usage]:
        call = request if model is None else request.model_copy(update={"model": model})
        async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
            return await ctx.llm.structured(call, ListReview)

    # Retries by reason, then the backup models (recovery.fallback_models), like
    # every other role call; before 2026-12-23 this stage only tried its own
    # model twice, so a slow provider lost the review.
    recovered, _ = await _recover(ctx, role_id, request.model, attempt)
    if recovered.value is not None:
        review, usage = recovered.value
        await record_usage(ctx, role_id, usage)
        return review
    error = recovered.error
    errors = [f"{type(error).__name__}: {error}"] if error is not None else []
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {
            "role": role_id,
            "message": "no usable list review; keeping the list as it is",
            "errors": errors,
        },
        key=ctx.key("list-review-error"),
    )
    return None


async def _apply_changes(ctx: MeetingContext, content: dict[str, Any]) -> None:
    """Write the review's edits once, even when the stage runs again."""
    source = f"meeting:{ctx.meeting_id}"
    done = {
        (c.symbol, c.action)
        for c in await ctx.store.list_changes()
        if c.source == source
    }
    for action, field in ((ListAction.REMOVE, "removes"), (ListAction.ADD, "adds")):
        for entry in content[field]:
            if (entry["symbol"], action) not in done:
                await ctx.store.add_list_change(
                    entry["symbol"], action, entry["reason"], source, ctx.clock.now()
                )


async def _holdings(ctx: MeetingContext, role_id: str) -> list[str]:
    """Held symbols, asked twice; a failure is reported, never silent."""
    error: BrokerGatewayError | None = None
    for _ in range(2):
        try:
            account = await ctx.readonly.get_account()
            # The core ETF has its own review; it is not analysed like a stock.
            return [
                p.symbol
                for p in account.positions
                if not ctx.universe.is_core(p.symbol)
            ]
        except BrokerGatewayError as failure:
            error = failure
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {
            "role": role_id,
            "message": "account unavailable: holdings could not be added to "
            "today's analysis",
            "errors": [str(error)],
        },
        key=ctx.key("list-review-account"),
    )
    return []


async def run_list_review(
    ctx: MeetingContext, stage: StageConfig, state: MeetingState
) -> dict[str, Any]:
    if state["symbols"]:
        return {}  # started with explicit symbols (tests, demos): nothing to choose
    role_id = stage.roles[0]
    key = ctx.key("list-review")
    recorded = await ctx.store.event_by_key(ctx.meeting_id, key)
    if recorded is None:
        held = await _holdings(ctx, role_id)
        entries = current_list(await ctx.store.list_changes())
        current = [(e.symbol, e.reason) for e in entries]
        review = await _review(ctx, role_id, await _messages(ctx, current, held))
        outcome = apply_review(
            review or ListReview(adds=[], removes=[], picks=[]),
            [symbol for symbol, _ in current],
            ctx.universe.pick_pool(),
            held,
        )
        content = _event_content(outcome)
        await ctx.events.append(
            ctx.meeting_id, role_id, EventType.LIST_REVIEW, content, key=key
        )
    else:
        content = recorded.content
    await _apply_changes(ctx, content)
    symbols: list[str] = list(content["symbols"])
    await ctx.store.set_meeting_symbols(ctx.meeting_id, symbols)
    return {"symbols": symbols}


STAGE_RUNNERS[StageKind.LIST_REVIEW] = run_list_review


# --- later rounds: choose again while nothing has passed ---------------------------

ROUND_SIZE = 4
_OPENING_RATINGS = frozenset({Rating.BUY, Rating.OVERWEIGHT})


class MorePicks(BaseModel):
    picks: list[ListItem]
    """Up to ROUND_SIZE symbols from the remaining list; empty when none is
    worth a full analysis."""


def opened_count(state: MeetingState) -> int:
    """Symbols whose final decision opens or adds a position."""
    count = 0
    for work in state["work"].values():
        if work.get("core"):
            continue  # the core ETF is not one of the picks
        final = final_decision(work)
        if final is not None and final.rating in _OPENING_RATINGS:
            count += 1
    return count


def remaining_candidates(
    listed: Sequence[str], pool: Collection[str], analysed: Collection[str]
) -> list[str]:
    """Listed pool symbols not analysed yet, in list order."""
    return [s for s in listed if s in pool and s not in analysed]


def accept_more(
    review: MorePicks, remaining: Sequence[str]
) -> tuple[list[ListItem], list[tuple[ListItem, str]]]:
    """The picks code allows: from the remaining symbols, once each, at most
    ROUND_SIZE. Refused entries come back with the reason."""
    accepted: list[ListItem] = []
    dropped: list[tuple[ListItem, str]] = []
    for item in map(_clean, review.picks):
        if item.symbol not in remaining:
            dropped.append((item, "not among the remaining candidates"))
        elif any(a.symbol == item.symbol for a in accepted):
            continue
        elif len(accepted) >= ROUND_SIZE:
            dropped.append((item, f"over the limit of {ROUND_SIZE}"))
        else:
            accepted.append(item)
    return accepted, dropped


def _rejections(state: MeetingState) -> list[str]:
    lines: list[str] = []
    for symbol in state["symbols"]:
        final = final_decision(state["work"].get(symbol, {}))
        if final is None:
            lines.append(f"- {symbol}: no decision")
            continue
        lines.append(f"- {symbol}: {final.rating.value}; {final.rationale[:240]}")
    return lines


async def _round_messages(
    ctx: MeetingContext,
    state: MeetingState,
    remaining: Sequence[tuple[str, str]],
    round_number: int,
) -> list[str]:
    prompt = await list_review_prompt(ctx)
    return [
        prompt,
        f"Round {round_number}: {opened_count(state)} of "
        f"{ctx.kind_config.list_pass_goal} wanted symbols have passed so far. "
        f"Choose up to {ROUND_SIZE} different symbols from the remaining "
        "candidates below, "
        "ones that avoid what sank the refused ones. The meeting goes on until "
        "enough symbols pass or the list is used up, so name the best of what is "
        "left even if none looks good. Do not repeat a symbol.",
        "Analysed so far and what each got:\n" + "\n".join(_rejections(state)),
        "Remaining candidates:\n"
        + "\n".join(f"- {symbol}: {reason}" for symbol, reason in remaining),
        *await _market_lines(ctx),
        *await meeting_card(ctx),
        *await _entry_lines(ctx, [symbol for symbol, _ in remaining]),
        *ctx.briefing_lines,
    ]


async def _choose_more(
    ctx: MeetingContext, role_id: str, messages: list[str]
) -> MorePicks | None:
    request = await _request(ctx, role_id, None, messages)
    errors: list[str] = []
    for _ in range(2):
        try:
            async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
                review, usage = await ctx.llm.structured(request, MorePicks)
            await record_usage(ctx, role_id, usage)
            return review
        except Exception as error:
            errors.append(f"{type(error).__name__}: {error}")
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {
            "role": role_id,
            "message": "no usable next round of picks; the meeting ends here",
            "errors": errors,
        },
        key=ctx.key("list-round-error"),
    )
    return None


async def run_list_round(
    ctx: MeetingContext, role_id: str, state: MeetingState
) -> dict[str, Any]:
    """After a round with nothing opened, pick the next symbols from the list.

    Returns the state update: more symbols and the new round number, or nothing
    when enough symbols passed, the rounds ran out or the list is used up. A
    review that names none (or fails) does not stop it: the next symbols in
    list order are taken. The event is written first, so a resumed meeting
    repeats nothing.
    """
    round_number = state.get("round", 1)
    key = ctx.key("list-round")
    recorded = await ctx.store.event_by_key(ctx.meeting_id, key)
    if recorded is not None:
        added: list[str] = list(recorded.content.get("added", []))
    else:
        added = []
        why = ""
        wrote = False
        if opened_count(state) >= ctx.kind_config.list_pass_goal:
            why = "enough symbols passed"
        elif round_number >= ctx.kind_config.max_list_rounds:
            why = "the rounds are used up"
        else:
            entries = current_list(await ctx.store.list_changes())
            names = remaining_candidates(
                [e.symbol for e in entries],
                ctx.universe.pick_pool(),
                state["symbols"],
            )
            reasons = {e.symbol: e.reason for e in entries}
            if not names:
                why = "the list is used up"
            else:
                messages = await _round_messages(
                    ctx, state, [(s, reasons[s]) for s in names], round_number + 1
                )
                review = await _choose_more(ctx, role_id, messages)
                accepted, dropped = accept_more(review or MorePicks(picks=[]), names)
                if not accepted:
                    # The meeting runs the list through; a review that names
                    # nothing (or fails) does not end it early.
                    benchmarks = set(ctx.universe.seed.always)
                    fillers = [s for s in names if s not in benchmarks]
                    accepted = [
                        ListItem(symbol=s, reason=reasons[s])
                        for s in fillers[:ROUND_SIZE]
                    ]
                added = [item.symbol for item in accepted]
                why = "next round"
                await ctx.events.append(
                    ctx.meeting_id,
                    role_id,
                    EventType.LIST_REVIEW,
                    {
                        "round": round_number + 1,
                        "adds": [],
                        "removes": [],
                        "picks": _items(accepted),
                        "dropped": [
                            {**item.model_dump(), "why": reason}
                            for item, reason in dropped
                        ],
                        "symbols": [*state["symbols"], *added],
                        "added": added,
                    },
                    key=key,
                )
                wrote = True
        if not wrote:
            await ctx.events.append(
                ctx.meeting_id,
                SYSTEM,
                EventType.STATUS,
                {"stage": "list_round", "stopped": why, "round": round_number},
                key=key,
            )
    if not added:
        return {}
    symbols = [*state["symbols"], *added]
    await ctx.store.set_meeting_symbols(ctx.meeting_id, symbols)
    return {"symbols": symbols, "round": round_number + 1}
