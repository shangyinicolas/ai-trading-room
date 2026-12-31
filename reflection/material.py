"""What the coach reads: a capped summary of the period's meetings.

Everything here is code; no model is called. Broker errors become a line in
the text so a reflection never fails because the broker is down.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from meeting.broker_gateway import AccountInfo
from meeting.config import RoleConfig, RoleKind, RolesConfig
from meeting.events import EventType
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from reflection.rules import current_prompt
from trackrecord.models import CallOutcome, HorizonStats, TrackRecord

TRUNCATED = "(material truncated)"
EXCERPT_CAP = 8_000
_SPEECH_CHARS = 400
_SHORT_SPEECH_CHARS = 150
_RATIONALE_CHARS = 300
_MEETINGS_LOOKED_AT = 200
_FEEDBACK_CHARS = 300
_FEEDBACK_ANSWER_CHARS = 150
_TRACK_RECORD_CALLS = 30
NO_TRACK_RECORD = "No track record yet."


class MaterialBroker(Protocol):
    async def get_quote(self, symbol: str) -> Decimal | None: ...

    async def get_orders(self) -> list[dict[str, Any]]: ...

    async def get_fills(self) -> list[dict[str, Any]]: ...

    async def get_account(self) -> AccountInfo: ...


@dataclass(frozen=True)
class Material:
    text: str
    meeting_ids: tuple[str, ...]
    truncated: bool
    feedback: tuple["Feedback", ...] = ()
    """The user's @role messages shown to the coach, oldest first."""

    @property
    def feedback_roles(self) -> tuple[str, ...]:
        """Roles the user sent an @ message to, most pushed back on first."""
        counts: dict[str, int] = {}
        for item in self.feedback:
            counts[item.role_id] = counts.get(item.role_id, 0) + 1
        return tuple(r for r, _ in sorted(counts.items(), key=lambda p: -p[1]))


@dataclass(frozen=True)
class Feedback:
    """One message the user sent to a role with @, and the role's answer."""

    meeting_id: str
    symbol: str | None
    role_id: str
    text: str
    answer: str | None


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _resolve_role(roles: RolesConfig, coach: str | None, typed: str) -> str | None:
    """Match ``@typed`` to an LLM role id or display name, ignoring case and spacing."""

    def norm(text: str) -> str:
        return text.lower().replace(" ", "").replace("_", "").replace("-", "")

    wanted = norm(typed)
    for role in roles.roles:
        if role.id == coach or role.kind is not RoleKind.LLM:
            continue
        if wanted in (norm(role.id), norm(role.display_name)):
            return role.id
    return None


async def collect_feedback(
    store: MeetingStore,
    roles: RolesConfig,
    meetings: Sequence[MeetingRecord],
    coach: str | None,
) -> list[Feedback]:
    """The user's @role messages in ``meetings``, oldest first. A plain message,
    or a click on Confirm, is not feedback to a role."""
    found: list[Feedback] = []
    for meeting in meetings:
        events = await store.events(meeting.meeting_id)
        for event in events:
            if event.type is not EventType.USER_MESSAGE:
                continue
            mention = event.content.get("mention")
            if not isinstance(mention, str) or event.content.get("confirm"):
                continue
            role_id = _resolve_role(roles, coach, mention)
            if role_id is None:
                continue
            answer = next(
                (
                    str(e.content.get("text", ""))
                    for e in events
                    if e.type is EventType.SPEECH
                    and e.parent_seq == event.seq
                    and e.sender == role_id
                ),
                None,
            )
            found.append(
                Feedback(
                    meeting.meeting_id,
                    event.symbol,
                    role_id,
                    str(event.content.get("text", "")),
                    answer,
                )
            )
    return found


def _feedback_lines(items: Sequence[Feedback]) -> list[str]:
    if not items:
        return []
    counts: dict[str, int] = {}
    for item in items:
        counts[item.role_id] = counts.get(item.role_id, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: -pair[1])
    lines = [
        "## User feedback (messages the user sent to one role with @; newest last)",
        "  roles pushed back on: " + ", ".join(f"{r} ({n})" for r, n in ranked),
    ]
    for item in items:
        where = f" {item.symbol}" if item.symbol else ""
        said = _cut(item.text, _FEEDBACK_CHARS)
        lines.append(
            f'  [meeting {item.meeting_id}{where}] user -> {item.role_id}: "{said}"'
        )
        if item.answer is None:
            lines.append(f"    {item.role_id} did not answer")
        else:
            reply = _cut(item.answer, _FEEDBACK_ANSWER_CHARS)
            lines.append(f'    {item.role_id} answered: "{reply}"')
    return lines


def _verdict(signal: float, move: float | None) -> str:
    if signal == 0 or move is None:
        return "n/a"
    return "right" if (signal > 0) == (move > 0) else "wrong"


def _judged(outcome: CallOutcome, index: int | None) -> float | None:
    """The move a call is judged on: relative to SPY, or its own for SPY and
    the index ETFs, which the track record leaves without a relative move."""
    if index is None:
        return None
    relative = outcome.relative[index]
    return relative if relative is not None else outcome.returns[index]


def _move(outcome: CallOutcome, index: int | None) -> str:
    if index is None or index >= len(outcome.returns):
        return "n/a"
    scored = index < len(outcome.status) and outcome.status[index] == "scored"
    absolute = outcome.returns[index]
    if not scored or absolute is None:
        return "n/a"
    relative = outcome.relative[index]
    verdict = _verdict(outcome.signal, _judged(outcome, index))
    if relative is None:
        return (
            f"abs {absolute * 100:+.1f}% (index ETF, judged on its own move) {verdict}"
        )
    return f"abs {absolute * 100:+.1f}%, vs SPY {relative * 100:+.1f}% {verdict}"


def _horizon_index(record: TrackRecord, days: int) -> int | None:
    return record.horizons.index(days) if days in record.horizons else None


def _summary_line(
    record: TrackRecord,
    role_id: str,
    calls: int,
    stats: list[HorizonStats],
    minimum: int,
) -> str:
    parts: list[str] = []
    for days in (1, 5):
        index = _horizon_index(record, days)
        stat = None if index is None else stats[index]
        if stat is None or stat.hit_rate is None:
            parts.append(f"{days}d hit rate n/a")
            continue
        interval = (
            f" ({stat.hit_low * 100:.0f}-{stat.hit_high * 100:.0f}%)"
            if stat.hit_low is not None and stat.hit_high is not None
            else ""
        )
        parts.append(
            f"{days}d hit rate {stat.hit_rate * 100:.0f}%{interval} "
            f"over {stat.directional} directional calls"
        )
    day1 = _horizon_index(record, 1)
    scored = 0 if day1 is None else stats[day1].directional
    sample = (
        f" (below the minimum sample of {minimum}: not a conclusion)"
        if scored < minimum
        else ""
    )
    return f"  {role_id}: {calls} calls, " + "; ".join(parts) + sample


async def _track_record_lines(
    store: MeetingStore, min_sample: int | None = None
) -> list[str]:
    header = (
        "## Track record (each call shows its absolute move and its move "
        "relative to SPY; a call is judged right or wrong on the relative move, "
        "except SPY, QQQ and other index ETFs, judged on their own move; ranges "
        "are 95% intervals)"
    )
    try:
        latest = await store.latest_track_record()
        if latest is None:
            return [header, f"  {NO_TRACK_RECORD}"]
        record = TrackRecord.model_validate(latest[1])
        day1 = _horizon_index(record, 1)
        calls: list[tuple[CallOutcome, str, str]] = []
        lines = [header]
        for role in record.roles:
            minimum = record.min_sample if min_sample is None else min_sample
            lines.append(
                _summary_line(record, role.role_id, role.calls, role.horizons, minimum)
            )
            for symbol in role.symbols:
                for outcome in symbol.outcomes:
                    matured = (
                        day1 is not None
                        and day1 < len(outcome.status)
                        and outcome.status[day1] == "scored"
                    )
                    if matured:
                        calls.append((outcome, role.role_id, symbol.symbol))

        def rank(item: tuple[CallOutcome, str, str]) -> tuple[int, float, str, str]:
            outcome = item[0]
            verdict = _verdict(outcome.signal, _judged(outcome, day1))
            group = {"wrong": 0, "right": 1}.get(verdict, 2)
            return (group, -abs(outcome.signal), outcome.meeting_id, item[1])

        calls.sort(key=rank)
        for outcome, role_id, symbol in calls[:_TRACK_RECORD_CALLS]:
            lines.append(
                f"  {outcome.made_at.date().isoformat()} {role_id} {symbol} "
                f"{outcome.label} (signal {outcome.signal:+.2f}): "
                f"1d {_move(outcome, day1)}, "
                f"5d {_move(outcome, _horizon_index(record, 5))} "
                f"[meeting {outcome.meeting_id}]"
            )
        if not calls:
            lines.append("  no call has matured yet")
        return lines
    except Exception:
        return [header, f"  {NO_TRACK_RECORD}"]


async def role_samples(store: MeetingStore) -> dict[str, int]:
    """Scored 1-day directional calls per role in the latest track record."""
    try:
        latest = await store.latest_track_record()
        if latest is None:
            return {}
        record = TrackRecord.model_validate(latest[1])
        day1 = _horizon_index(record, 1)
        if day1 is None:
            return {}
        return {role.role_id: role.horizons[day1].directional for role in record.roles}
    except Exception:
        return {}


def _decision_line(symbol: str, content: dict[str, Any]) -> str:
    final = content.get("final") or {}
    rating = final.get("rating", "?")
    weight = final.get("target_weight_pct", "?")
    rationale = _cut(str(final.get("rationale", "")), _RATIONALE_CHARS)
    return (
        f"  decision {symbol}: {rating}, target weight {weight}% "
        f"(a target, not a trade). {rationale}"
    )


async def _meeting_block(
    store: MeetingStore, meeting: MeetingRecord, speech_chars: int
) -> str:
    lines = [
        f"## Meeting {meeting.meeting_id} ({meeting.kind}, "
        f"{meeting.started_at:%Y-%m-%d %H:%M} UTC, {', '.join(meeting.symbols)})"
    ]
    for symbol, content in await store.meeting_decisions(meeting.meeting_id):
        lines.append(_decision_line(symbol, content))
    for review in await store.attendance_reviews(meeting.kind, limit=50):
        if review.meeting_id == meeting.meeting_id:
            summary = _cut(str(review.review.get("summary", "")), _RATIONALE_CHARS)
            lines.append(f"  attendance review: {summary}")
            break
    for event in await store.events(meeting.meeting_id):
        if event.type is EventType.SPEECH:
            text = _cut(str(event.content.get("text", "")), speech_chars)
            where = f" [{event.symbol}]" if event.symbol else ""
            lines.append(f"  {event.sender}{where}: {text}")
    return "\n".join(lines)


async def _finished_since(store: MeetingStore, since: datetime) -> list[MeetingRecord]:
    meetings = await store.list_meetings(
        _MEETINGS_LOOKED_AT, status=MeetingStatus.FINISHED
    )
    return sorted(
        (m for m in meetings if m.started_at >= since), key=lambda m: m.started_at
    )


@dataclass(frozen=True)
class _FillView:
    order_id: str
    side: str
    qty: Decimal
    price: Decimal
    at: datetime
    avg_cost: Decimal | None
    """Average cost before a sell; None for a buy."""


def _replay(fills: Sequence[dict[str, Any]]) -> list[_FillView]:
    """Every fill oldest first, with the average cost a sell realised against
    (buys average the cost, sells keep it: the virtual account's rule)."""
    held: dict[str, tuple[Decimal, Decimal]] = {}
    views: list[_FillView] = []
    rows = sorted(fills, key=lambda f: datetime.fromisoformat(str(f["filled_at"])))
    for fill in rows:
        symbol = str(fill["symbol"])
        side = str(fill["side"])
        qty, price = Decimal(str(fill["qty"])), Decimal(str(fill["price_usd"]))
        at = datetime.fromisoformat(str(fill["filled_at"]))
        held_qty, avg = held.get(symbol, (Decimal(0), Decimal(0)))
        if side == "buy":
            total = held_qty + qty
            held[symbol] = (total, (held_qty * avg + qty * price) / total)
            views.append(_FillView(str(fill["order_id"]), side, qty, price, at, None))
            continue
        cost = avg if held_qty > 0 else None
        held[symbol] = (max(held_qty - qty, Decimal(0)), avg)
        views.append(_FillView(str(fill["order_id"]), side, qty, price, at, cost))
    return views


def _fill_line(fill: _FillView) -> str:
    line = f"    fill {fill.qty} @ {fill.price} at {fill.at:%Y-%m-%d %H:%M} UTC"
    if fill.avg_cost is None or fill.avg_cost <= 0:
        return line
    realised = (fill.price - fill.avg_cost) * fill.qty
    share = (fill.price / fill.avg_cost - 1) * 100
    word = "loss" if realised < 0 else "gain"
    return (
        f"{line}, realised {word} {realised:+.2f} USD ({share:+.1f}% vs average "
        f"cost {fill.avg_cost:.2f})"
    )


def _order_line(order: dict[str, Any]) -> str:
    created = datetime.fromisoformat(str(order.get("created_at")))
    return (
        f"  {created:%Y-%m-%d %H:%M} UTC {order.get('symbol')} {order.get('side')} "
        f"{order.get('qty')} limit {order.get('limit_price_usd', '?')}: "
        f"{order.get('status')} (source {order.get('source')}, decision "
        f"{order.get('decision_id', '?')})"
    )


def rebalance_rule(min_delta: Decimal | None) -> str:
    """How a decision's target weight becomes an order (sizing/orders.py)."""
    gap = (
        f"at least {(min_delta * 100).normalize():f}% of equity"
        if min_delta is not None
        else "at least the configured share of equity"
    )
    return (
        "  How decisions become orders: a decision's target weight is a target, "
        "not a trade. Code places an order only when the target differs from "
        f"the current holding by {gap}; a smaller change is skipped. A buy is "
        "skipped while the price is below the average cost. A target of 0 sells "
        "the whole position. Judge position changes by the orders and fills "
        "below, never by the targets."
    )


async def _order_lines(
    broker: MaterialBroker, keep: Callable[[dict[str, Any]], bool]
) -> list[str]:
    """The orders ``keep`` picks, each with its fills; a missing piece is a line."""
    lines: list[str] = []
    try:
        orders = [o for o in await broker.get_orders() if keep(o)]
    except Exception as error:
        return [f"  orders unavailable: {error}"]
    fills: list[_FillView] | None
    try:
        fills = _replay(await broker.get_fills())
    except Exception as error:
        fills = None
        lines.append(f"  fills unavailable: {error}")
    for order in orders:
        try:
            lines.append(_order_line(order))
        except (TypeError, ValueError) as error:
            lines.append(f"  unreadable order {order.get('order_id')}: {error}")
            continue
        for fill in fills or []:
            if fill.order_id == order.get("order_id"):
                lines.append(_fill_line(fill))
    if not orders:
        lines.append("  no orders")
    return lines


def _since(since: datetime) -> Callable[[dict[str, Any]], bool]:
    def keep(order: dict[str, Any]) -> bool:
        return datetime.fromisoformat(str(order.get("created_at"))) >= since

    return keep


def _from_meeting(meeting_id: str) -> Callable[[dict[str, Any]], bool]:
    def keep(order: dict[str, Any]) -> bool:
        return str(order.get("decision_id", "")).startswith(f"{meeting_id}:")

    return keep


async def _position_lines(broker: MaterialBroker) -> list[str]:
    lines = ["## Positions now"]
    try:
        account = await broker.get_account()
    except Exception as error:
        return [*lines, f"  positions unavailable: {error}"]
    for p in account.positions:
        lines.append(
            f"  {p.symbol}: {p.qty} shares, average cost {p.avg_cost_usd:.2f}, "
            f"price {p.price_usd:.2f}, {p.weight_pct * 100:.1f}% of equity"
        )
    if not account.positions:
        lines.append("  no positions")
    return lines


async def _broker_lines(
    broker: MaterialBroker | None,
    since: datetime,
    symbols: Sequence[str],
    min_delta: Decimal | None = None,
) -> list[str]:
    if broker is None:
        return ["## Broker", "  no broker connection"]
    lines = [
        "## What actually traded this period (orders and fills from the broker)",
        rebalance_rule(min_delta),
        *await _order_lines(broker, _since(since)),
        *await _position_lines(broker),
        "## Latest prices (now, after the meetings)",
    ]
    try:
        for symbol in symbols:
            price = await broker.get_quote(symbol)
            lines.append(f"  {symbol}: {price if price is not None else 'unknown'}")
    except Exception as error:
        lines.append(f"  broker unavailable: {error}")
    return lines


async def _role_lines(
    store: MeetingStore,
    roles: RolesConfig,
    since: datetime,
    project_root: Path | None,
) -> list[str]:
    lines = ["## Cost per role this period (USD)"]
    for role_id, cost in sorted((await store.llm_cost_by_role_since(since)).items()):
        lines.append(f"  {role_id}: {cost:.2f}")
    lines.append("## Current lessons (id: text)")
    lessons = await store.active_lessons()
    for lesson in lessons:
        lines.append(f"  {lesson.role_id} #{lesson.lesson_id}: {lesson.text}")
    if not lessons:
        lines.append("  none")
    lines.append("## Current lessons on stocks (symbol #id: text)")
    symbol_lessons = await store.active_symbol_lesson_rows()
    for lesson in symbol_lessons:
        lines.append(f"  {lesson.symbol} #{lesson.lesson_id}: {lesson.text}")
    if not symbol_lessons:
        lines.append("  none")
    lines.append(
        "## LLM roles and the data tools each can call (a role sees only its own "
        "tools, the meeting's briefing and what earlier roles said; never blame "
        "a role for data it could not get)"
    )
    for role in roles.roles:
        if role.kind is RoleKind.LLM:
            prompt = (
                current_prompt(project_root, roles, role.id)
                if project_root is not None
                else None
            )
            size = f", prompt {len(prompt)} characters" if prompt else ""
            lines.append(
                f"  {role.id} ({role.display_name}, model {role.model}{size}); "
                f"tools: {role_tools(role)}"
            )
    return lines


def role_tools(role: RoleConfig) -> str:
    """The data servers a role may call, with the allow list where it has one."""
    if not role.mcp_servers:
        return "none"
    parts: list[str] = []
    for server in role.mcp_servers:
        allowed = role.tools.get(server)
        parts.append(f"{server} ({', '.join(allowed)} only)" if allowed else server)
    return ", ".join(parts)


async def build_material(
    store: MeetingStore,
    broker: MaterialBroker | None,
    roles: RolesConfig,
    *,
    since: datetime,
    cap: int = 60_000,
    project_root: Path | None = None,
    feedback_limit: int = 0,
    coach: str | None = None,
    allow_empty: bool = False,
    rebalance_min_delta: Decimal | None = None,
    min_sample: int | None = None,
) -> Material:
    """The finished meetings started at or after ``since``, within ``cap``.

    ``feedback_limit`` above zero adds the newest that many user @role messages
    (and the roles' answers) in a section that is never truncated away.
    ``allow_empty`` gives the roles, lessons and costs even when no meeting
    finished in the period (a reflection the user asked for directly)."""
    meetings = await _finished_since(store, since)
    if not meetings and not allow_empty:
        return Material("", (), False)
    feedback: list[Feedback] = []
    if feedback_limit > 0:
        feedback = (await collect_feedback(store, roles, meetings, coach))[
            -feedback_limit:
        ]
    symbols: list[str] = []
    for meeting in meetings:
        for symbol, _ in await store.meeting_decisions(meeting.meeting_id):
            if symbol not in symbols:
                symbols.append(symbol)
    tail = "\n".join(
        [
            *await _broker_lines(broker, since, symbols, rebalance_min_delta),
            *await _role_lines(store, roles, since, project_root),
            *_feedback_lines(feedback),
            *await _track_record_lines(store, min_sample),
        ]
    )
    shown = tuple(feedback)
    truncated = False
    for speech_chars in (_SPEECH_CHARS, _SHORT_SPEECH_CHARS):
        blocks = [await _meeting_block(store, m, speech_chars) for m in meetings]
        text = "\n\n".join([*blocks, tail])
        if len(text) <= cap:
            return Material(
                text,
                tuple(m.meeting_id for m in meetings),
                truncated,
                shown,
            )
        truncated = True
    kept = list(zip(meetings, blocks, strict=True))
    while kept:
        text = "\n\n".join([TRUNCATED, *(b for _, b in kept), tail])
        if len(text) <= cap:
            return Material(text, tuple(m.meeting_id for m, _ in kept), True, shown)
        kept.pop(0)
    text = "\n\n".join([TRUNCATED, tail])[:cap]
    return Material(text, (), True, shown)


async def interview_excerpt(
    store: MeetingStore,
    meeting_id: str,
    role_id: str,
    broker: MaterialBroker | None,
    feedback: Sequence[Feedback] = (),
) -> str:
    """What a role sees in its interview: its own words, what the user said to
    it, and what happened."""
    lines = [f"## Your words in meeting {meeting_id}"]
    for event in await store.events(meeting_id):
        if event.type is EventType.SPEECH and event.sender == role_id:
            where = f" [{event.symbol}]" if event.symbol else ""
            lines.append(
                f"  you{where}: {_cut(str(event.content.get('text', '')), 600)}"
            )
    said = [f for f in feedback if f.meeting_id == meeting_id and f.role_id == role_id]
    if said:
        lines.append("## What the user said to you in this meeting")
        for item in said:
            lines.append(f'  user: "{_cut(item.text, _FEEDBACK_CHARS)}"')
            if item.answer is not None:
                lines.append(f'  you: "{_cut(item.answer, _FEEDBACK_ANSWER_CHARS)}"')
    lines.append("## The meeting's decisions")
    decisions = await store.meeting_decisions(meeting_id)
    for symbol, content in decisions:
        lines.append(_decision_line(symbol, content))
    if broker is not None:
        lines.append("## Orders placed from this meeting's decisions")
        lines.extend(await _order_lines(broker, _from_meeting(meeting_id)))
        lines.append(
            "## After the fact: prices now (you did not have these when you decided)"
        )
        for symbol, _ in decisions:
            try:
                price = await broker.get_quote(symbol)
            except Exception as error:
                lines.append(f"  {symbol}: unavailable ({error})")
                continue
            lines.append(f"  {symbol}: {price if price is not None else 'unknown'}")
    text = "\n".join(lines)
    return text if len(text) <= EXCERPT_CAP else text[: EXCERPT_CAP - 3] + "..."
