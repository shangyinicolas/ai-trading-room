"""Probe each data source from code and render a short status card.

No LLM is involved: every probe checks one source, and a failure or a timeout
becomes a ``missing`` item rather than an exception that stops the meeting.
"""

import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Literal

from mcp.client import Client
from pydantic import BaseModel

from core.calendar import TradingCalendar
from core.clock import NEW_YORK
from mcp_servers.data.__main__ import SERVERS
from mcp_servers.data.models import Unavailable
from meeting.broker_gateway import BrokerGateway
from scheduler.market import McpReference
from universe.seed import SeedData

TIMED_OUT_EARLIER = "skipped: timed out earlier in this meeting"
PROBE_TIMEOUT_S = 15.0
_TIMEOUT_PREFIX = "no answer within"
_NEWS_WINDOW_DAYS = 7
_EARNINGS_WINDOW_TRADING_DAYS = 5
_BREADTH_LAG_TRADING_DAYS = 1
_BREADTH_STALE_PREFIX = "stale"
_ALL_OK = "Data status: all sources answered."
_INSTRUCTION = (
    "Judgements that depend on the stale or missing data must say so and carry "
    "lower confidence; do not fill the gap from memory."
)


class SourceState(StrEnum):
    OK = "ok"
    STALE = "stale"
    MISSING = "missing"
    NOTE = "note"


class StatusItem(BaseModel):
    source: str
    state: SourceState
    detail: str


class DataStatus(BaseModel):
    scope: Literal["meeting", "symbol"]
    symbol: str | None = None
    items: list[StatusItem]

    @property
    def problems(self) -> list[StatusItem]:
        return [
            item
            for item in self.items
            if item.state in (SourceState.STALE, SourceState.MISSING)
        ]


def latest_closed_day(calendar: TradingCalendar, now: datetime) -> date:
    """Today when it is a trading day already past its close, else the most
    recent earlier trading day."""
    today = calendar.ny_date(now)
    close = calendar.close_time(today)
    if close is not None and now.astimezone(NEW_YORK).time() >= close:
        return today
    day = today - timedelta(days=1)
    while not calendar.is_trading_day(day):
        day -= timedelta(days=1)
    return day


async def _probe(
    source: str,
    probe: Callable[[], Awaitable[StatusItem]],
    timeout_s: float,
) -> StatusItem:
    try:
        return await asyncio.wait_for(probe(), timeout_s)
    except TimeoutError:
        return StatusItem(
            source=source,
            state=SourceState.MISSING,
            detail=f"no answer within {timeout_s:g}s",
        )
    except Exception as error:
        reason = str(error) or type(error).__name__
        return StatusItem(
            source=source, state=SourceState.MISSING, detail=f"failed: {reason}"
        )


def timed_out(item: StatusItem) -> bool:
    return item.state is SourceState.MISSING and item.detail.startswith(_TIMEOUT_PREFIX)


def _missing(source: str, reason: str) -> StatusItem:
    return StatusItem(source=source, state=SourceState.MISSING, detail=reason)


def _servers_item(servers: Sequence[str], expected: Sequence[str]) -> StatusItem:
    absent = [name for name in expected if name not in servers]
    if absent:
        return _missing("data servers", f"not running: {', '.join(absent)}")
    return StatusItem(
        source="data servers",
        state=SourceState.OK,
        detail=f"all {len(expected)} running",
    )


async def _account_item(readonly: BrokerGateway) -> StatusItem:
    try:
        await readonly.get_account()
    except Exception as error:
        return _missing("account", f"failed: {type(error).__name__}")
    return StatusItem(source="account", state=SourceState.OK, detail="account read")


async def _breadth_item(
    market: SeedData | None, calendar: TradingCalendar, now: datetime
) -> StatusItem:
    if market is None:
        return _missing("breadth", "no market-data server")
    answer = await market.breadth()
    if isinstance(answer, Unavailable):
        if answer.reason.startswith(_BREADTH_STALE_PREFIX):
            return StatusItem(
                source="breadth", state=SourceState.STALE, detail=answer.reason
            )
        return _missing("breadth", answer.reason)
    expected = latest_closed_day(calendar, now)
    lag = calendar.trading_days_after(answer.data_date, expected)
    if lag > _BREADTH_LAG_TRADING_DAYS:
        return StatusItem(
            source="breadth",
            state=SourceState.STALE,
            detail=f"breadth data date {answer.data_date}, expected {expected}",
        )
    return StatusItem(
        source="breadth",
        state=SourceState.OK,
        detail=f"breadth data date {answer.data_date}",
    )


async def meeting_status(
    *,
    servers: Sequence[str],
    readonly: BrokerGateway,
    market: SeedData | None,
    calendar: TradingCalendar,
    now: datetime,
    expected_servers: Sequence[str] = SERVERS,
) -> DataStatus:
    account, breadth = await asyncio.gather(
        _probe("account", lambda: _account_item(readonly), PROBE_TIMEOUT_S),
        _probe(
            "breadth", lambda: _breadth_item(market, calendar, now), PROBE_TIMEOUT_S
        ),
    )
    return DataStatus(
        scope="meeting",
        symbol=None,
        items=[_servers_item(servers, expected_servers), account, breadth],
    )


async def _bars_item(
    symbol: str, market: SeedData | None, expected: date
) -> StatusItem:
    if market is None:
        return _missing("bars", "no market-data server")
    answer = await market.bars(symbol, 5)
    if isinstance(answer, Unavailable):
        return _missing("bars", answer.reason)
    if not answer.bars:
        return _missing("bars", "no daily bars returned")
    last = answer.bars[-1].day
    if last < expected:
        return StatusItem(
            source="bars",
            state=SourceState.STALE,
            detail=f"last daily bar {last}, expected {expected}",
        )
    return StatusItem(
        source="bars", state=SourceState.OK, detail=f"last daily bar {last}"
    )


async def _quote_item(symbol: str, readonly: BrokerGateway) -> StatusItem:
    price = await readonly.get_quote(symbol)
    if price is None:
        return _missing("quote", "no quote returned")
    return StatusItem(source="quote", state=SourceState.OK, detail=f"last {price}")


async def _news_item(
    symbol: str, reference: McpReference, calendar: TradingCalendar, now: datetime
) -> StatusItem:
    answer = await reference.news(symbol, 10)
    if isinstance(answer, Unavailable):
        return _missing("news", answer.reason)
    today = calendar.ny_date(now)
    newest = max(
        (calendar.ny_date(item.published_at) for item in answer.items), default=None
    )
    if newest is None or (today - newest).days > _NEWS_WINDOW_DAYS:
        return StatusItem(
            source="news",
            state=SourceState.NOTE,
            detail=f"no headline in the last {_NEWS_WINDOW_DAYS} days",
        )
    age = (today - newest).days
    unit = "day" if age == 1 else "days"
    return StatusItem(
        source="news",
        state=SourceState.OK,
        detail=f"newest headline {newest} ({age} {unit} old)",
    )


async def _earnings_item(
    symbol: str, reference: McpReference, calendar: TradingCalendar, now: datetime
) -> StatusItem:
    answer = await reference.next_earnings(symbol)
    if isinstance(answer, Unavailable):
        return _missing("earnings", answer.reason)
    if answer is None:
        return StatusItem(
            source="earnings",
            state=SourceState.NOTE,
            detail="no upcoming earnings date",
        )
    today = calendar.ny_date(now)
    soon = (
        today <= answer
        and calendar.trading_days_after(today, answer) <= _EARNINGS_WINDOW_TRADING_DAYS
    )
    return StatusItem(
        source="earnings",
        state=SourceState.NOTE if soon else SourceState.OK,
        detail=f"next earnings {answer}",
    )


async def symbol_status(
    symbol: str,
    *,
    readonly: BrokerGateway,
    market: SeedData | None,
    news: Client | None,
    fundamentals: Client | None,
    calendar: TradingCalendar,
    now: datetime,
    timeout_s: float = PROBE_TIMEOUT_S,
    skip: Collection[str] = (),
) -> DataStatus:
    """``skip`` names the sources that already timed out in this meeting; they
    are marked missing without being asked again."""
    reference = McpReference(news=news, fundamentals=fundamentals)
    expected = latest_closed_day(calendar, now)
    probes: dict[str, Callable[[], Awaitable[StatusItem]]] = {
        "bars": lambda: _bars_item(symbol, market, expected),
        "quote": lambda: _quote_item(symbol, readonly),
        "news": lambda: _news_item(symbol, reference, calendar, now),
        "earnings": lambda: _earnings_item(symbol, reference, calendar, now),
    }

    async def run(source: str) -> StatusItem:
        if source in skip:
            return _missing(source, TIMED_OUT_EARLIER)
        return await _probe(source, probes[source], timeout_s)

    items = await asyncio.gather(*(run(source) for source in probes))
    return DataStatus(scope="symbol", symbol=symbol, items=list(items))


def _line(item: StatusItem, prefix: str = "") -> str:
    return f"- {prefix}{item.source} [{item.state.value}]: {item.detail}"


def render(statuses: Sequence[DataStatus]) -> str:
    """One block. Meeting-level problems are merged in; the meeting-level
    items that are fine are not repeated."""
    lines: list[str] = []
    problems = False
    for status in statuses:
        prefix = f"{status.symbol} " if status.symbol else ""
        shown = (
            status.problems
            if status.scope == "meeting"
            else [i for i in status.items if i.state != SourceState.OK]
        )
        problems = problems or bool(status.problems)
        lines.extend(_line(item, prefix) for item in shown)
    if not lines:
        return _ALL_OK
    if not problems:
        return "\n".join([_ALL_OK, *lines])
    return "\n".join(["Data status:", *lines, _INSTRUCTION])
