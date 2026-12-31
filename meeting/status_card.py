"""The data status cards of one meeting: probed once, recorded once.

The meeting card is probed when the meeting starts and the symbol card the
first time a role needs that symbol. Each is stored as a ``data_status`` event
under a fixed key, so a resumed meeting reads the stored status back instead of
probing and writing again, and its cards read the same as before the crash.
A failure here only logs: the meeting never stops for a status card.
"""

import logging

from meeting.context import MeetingContext
from meeting.data_status import (
    DataStatus,
    meeting_status,
    render,
    symbol_status,
    timed_out,
)
from meeting.events import SYSTEM, EventType

logger = logging.getLogger(__name__)

NEWS = "news"
FUNDAMENTALS = "fundamentals"
MARKET_DATA = "market-data"
_MEETING_KEY = "data-status/meeting"


def _symbol_key(symbol: str) -> str:
    return f"data-status/symbol/{symbol}"


async def _stored(ctx: MeetingContext, key: str) -> DataStatus | None:
    earlier = await ctx.store.event_by_key(ctx.meeting_id, key)
    if earlier is None:
        return None
    return DataStatus.model_validate(earlier.content)


async def _record(ctx: MeetingContext, status: DataStatus, key: str) -> DataStatus:
    event = await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.DATA_STATUS,
        status.model_dump(mode="json"),
        symbol=status.symbol,
        key=key,
    )
    return DataStatus.model_validate(event.content)


async def meeting_data_status(ctx: MeetingContext) -> DataStatus:
    if ctx.data_status is not None:
        return ctx.data_status
    status = await _stored(ctx, _MEETING_KEY)
    if status is None:
        status = await _record(
            ctx,
            await meeting_status(
                servers=ctx.toolbox.servers,
                readonly=ctx.readonly,
                market=ctx.market,
                calendar=ctx.calendar,
                now=ctx.clock.now(),
                expected_servers=ctx.expected_servers,
            ),
            _MEETING_KEY,
        )
    ctx.data_status = status
    return status


async def symbol_data_status(ctx: MeetingContext, symbol: str) -> DataStatus:
    cached = ctx.symbol_data_status.get(symbol)
    if cached is not None:
        return cached
    status = await _stored(ctx, _symbol_key(symbol))
    if status is None:
        servers = ctx.toolbox.servers
        status = await _record(
            ctx,
            await symbol_status(
                symbol,
                readonly=ctx.readonly,
                market=ctx.market,
                news=ctx.toolbox.client(NEWS) if NEWS in servers else None,
                fundamentals=(
                    ctx.toolbox.client(FUNDAMENTALS)
                    if FUNDAMENTALS in servers
                    else None
                ),
                calendar=ctx.calendar,
                now=ctx.clock.now(),
                skip=ctx.timed_out_sources,
            ),
            _symbol_key(symbol),
        )
        ctx.timed_out_sources.update(i.source for i in status.items if timed_out(i))
    ctx.symbol_data_status[symbol] = status
    return status


async def meeting_card(ctx: MeetingContext) -> list[str]:
    """The meeting card as message lines; empty when it cannot be made."""
    try:
        return [render([await meeting_data_status(ctx)])]
    except Exception:
        logger.exception("meeting data status failed")
        return []


async def symbol_card(ctx: MeetingContext, symbol: str) -> str:
    """The symbol card with the meeting's problems merged in; empty when it
    cannot be made."""
    try:
        return render(
            [
                await meeting_data_status(ctx),
                await symbol_data_status(ctx, symbol),
            ]
        )
    except Exception:
        logger.exception("data status of %s failed", symbol)
        return ""
