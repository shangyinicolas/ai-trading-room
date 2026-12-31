"""An analyst's own last calls on a symbol, for the start of its report."""

import logging
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from meeting.context import MeetingContext
from trackrecord.models import CallOutcome, TrackRecord

logger = logging.getLogger(__name__)

CALLS_SHOWN = 3
HORIZONS_SHOWN = (1, 5)

MARKET_TZ = ZoneInfo("America/New_York")
BENCHMARK = "SPY"
DIRECTIONS = {"bullish": 1, "neutral": 0, "bearish": -1}

HEADER = (
    "Your own last calls on {symbol} (from the track record computed {when} "
    "New York time, open-to-open move against SPY):"
)
GUIDANCE = (
    "These are your earlier calls and what happened after. Use them as a "
    "reference only: do not hold a view to stay consistent with them, change "
    "it when the data changed, and do not draw conclusions from a handful of "
    "calls."
)


async def _record(ctx: MeetingContext) -> TrackRecord | None:
    if ctx.track_record_loaded:
        return ctx.track_record
    ctx.track_record_loaded = True
    try:
        latest = await ctx.store.latest_track_record()
    except Exception:
        logger.warning("track record snapshot could not be read", exc_info=True)
        return None
    if latest is None:
        return None
    try:
        ctx.track_record = TrackRecord.model_validate(latest[1])
    except ValidationError:
        logger.warning("track record snapshot is unreadable; briefing skips it")
    return ctx.track_record


def _move(call: CallOutcome, horizons: list[int], days: int) -> str:
    if days not in horizons:
        return "not matured"
    index = horizons.index(days)
    status = call.status[index] if index < len(call.status) else "pending"
    if status == "pending":
        return "not matured"
    relative = call.relative[index] if index < len(call.relative) else None
    if status != "scored" or relative is None:
        return "no price data"
    text = f"{relative * 100:+.1f}% vs SPY"
    if call.signal == 0 or relative == 0:
        return text
    return f"{text} {'right' if (call.signal > 0) == (relative > 0) else 'wrong'}"


def _label(call: CallOutcome) -> str:
    sign = (call.signal > 0) - (call.signal < 0)
    direction = DIRECTIONS.get(call.label)
    if direction is None or direction == sign:
        return call.label
    if direction == 0:
        return f"{call.label} (claims leaned {'bullish' if sign > 0 else 'bearish'})"
    return f"{call.label} (claims balanced it out)"


def _line(call: CallOutcome, horizons: list[int]) -> str:
    moves = "; ".join(
        f"{days} {'day' if days == 1 else 'days'} {_move(call, horizons, days)}"
        for days in HORIZONS_SHOWN
    )
    return f"- {call.entry_day.isoformat()}: {_label(call)}; {moves}"


async def own_record_line(ctx: MeetingContext, role_id: str, symbol: str) -> str:
    """The role's last calls on the symbol as one prompt block; empty when the
    flag is off, there is no readable snapshot or the role has no calls."""
    if not ctx.kind_config.track_record_in_briefing:
        return ""
    record = await _record(ctx)
    if record is None or symbol == BENCHMARK:
        return ""
    when = record.computed_at.astimezone(MARKET_TZ).strftime("%Y-%m-%d %H:%M")
    for role in record.roles:
        if role.role_id != role_id:
            continue
        for entry in role.symbols:
            if entry.symbol == symbol and entry.outcomes:
                calls = sorted(entry.outcomes, key=lambda c: c.made_at, reverse=True)[
                    :CALLS_SHOWN
                ]
                lines = [_line(call, record.horizons) for call in calls]
                return "\n".join(
                    [HEADER.format(symbol=symbol, when=when), *lines, GUIDANCE]
                )
    return ""
