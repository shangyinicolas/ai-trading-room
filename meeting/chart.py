"""Daily K-line data recorded in the meeting so the page can display it.

The meeting fetches the bars itself (code, not an LLM) from the market-data
server and stores them as a chart event, with the moving averages and ATR
worked out here in Decimal: the page only draws what it is given and never
calculates. Replays show the data the meeting saw.
"""

import asyncio
import logging
from decimal import Decimal
from typing import Any

from mcp_servers.data.indicators import atr, sma
from mcp_servers.data.models import Bars
from meeting.context import MeetingContext
from meeting.events import SYSTEM, EventType

logger = logging.getLogger(__name__)

MARKET_DATA = "market-data"
_DAYS = 120
_AVERAGES = (20, 50)
_ATR_DAYS = 14
_TIMEOUT_S = 20


async def record_chart(ctx: MeetingContext, symbol: str) -> None:
    """Store the symbol's daily bars once per meeting; any failure only logs."""
    if MARKET_DATA not in ctx.toolbox.servers:
        return
    key = ctx.key("chart")
    if await ctx.store.event_by_key(ctx.meeting_id, key) is not None:
        return
    try:
        async with asyncio.timeout(_TIMEOUT_S):
            result = await ctx.toolbox.client(MARKET_DATA).call_tool(
                "get_bars", {"symbol": symbol, "days": _DAYS}
            )
        content = result.structured_content
        if result.is_error or content is None or content.get("unavailable"):
            logger.info("no chart for %s: %s", symbol, content)
            return
        bars = Bars.model_validate(content)
    except Exception as error:  # a chart is never worth failing the meeting
        logger.warning("no chart for %s: %s", symbol, error)
        return
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.CHART,
        chart_content(bars),
        symbol=symbol,
        key=key,
    )


def chart_content(bars: Bars) -> dict[str, Any]:
    items = bars.bars
    closes = [bar.close_usd for bar in items]
    content: dict[str, Any] = {
        "interval": "1d",
        "source": bars.source,
        "as_of": bars.as_of.isoformat(),
        "bars": [
            {
                "day": bar.day.isoformat(),
                "open": str(bar.open_usd),
                "high": str(bar.high_usd),
                "low": str(bar.low_usd),
                "close": str(bar.close_usd),
                "volume": bar.volume,
            }
            for bar in items
        ],
    }
    for days in _AVERAGES:
        content[f"sma{days}"] = [
            {"day": items[i].day.isoformat(), "value": str(value)}
            for i in range(days - 1, len(items))
            if (value := sma(closes[: i + 1], days)) is not None
        ]
    range_usd = atr(items, _ATR_DAYS)
    content["atr_usd"] = None if range_usd is None else str(range_usd)
    return content


async def chart_atr(ctx: MeetingContext, symbol: str) -> Decimal | None:
    """The ATR recorded with this meeting's chart of ``symbol``, if any."""
    for event in reversed(await ctx.store.events(ctx.meeting_id)):
        if event.type is EventType.CHART and event.symbol == symbol:
            value = event.content.get("atr_usd")
            return None if value is None else Decimal(value)
    return None
