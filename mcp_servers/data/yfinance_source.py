"""yfinance: quotes (fallback), bars, fundamentals and news.

yfinance is synchronous and unofficial; every call runs in a worker thread and
any failure becomes an Unavailable answer instead of an exception.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import yfinance

from core.clock import UTC, Clock
from mcp_servers.data.models import (
    Bar,
    Bars,
    Fundamentals,
    News,
    NewsItem,
    QuoteSnapshot,
    Unavailable,
)

logger = logging.getLogger(__name__)
_SOURCE = "yfinance"

type TickerFactory = Callable[[str], Any]


def _decimal(value: Any) -> Decimal | None:
    """A Decimal from yfinance's floats, via their shortest repr; None if unusable."""
    if value is None:
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


class YFinanceSource:
    def __init__(
        self,
        ticker_factory: TickerFactory = yfinance.Ticker,
        *,
        clock: Clock,
        call_timeout_s: float = 15.0,
    ) -> None:
        self._ticker = ticker_factory
        self._clock = clock
        self._call_timeout_s = call_timeout_s

    async def _run[T](
        self, symbol: str, what: str, work: Callable[[], T]
    ) -> T | Unavailable:
        try:
            async with asyncio.timeout(self._call_timeout_s):
                return await asyncio.to_thread(work)
        except TimeoutError:
            logger.warning("yfinance %s for %s timed out", what, symbol)
            return Unavailable(
                reason=f"{what} timed out after {self._call_timeout_s}s",
                source=_SOURCE,
            )
        except Exception as error:
            logger.warning("yfinance %s for %s failed: %s", what, symbol, error)
            return Unavailable(reason=f"{what} failed: {error}", source=_SOURCE)

    def _history_bars(self, symbol: str, days: int) -> tuple[Bar, ...]:
        period = f"{max(days * 2, 5)}d"
        frame = self._ticker(symbol).history(period=period, interval="1d")
        bars: list[Bar] = []
        for stamp, row in frame.iterrows():
            prices = [
                _decimal(row[column]) for column in ("Open", "High", "Low", "Close")
            ]
            # A row without real prices (a halt, a half-filled bar) is skipped,
            # never turned into a zero price.
            if any(price is None for price in prices):
                continue
            open_usd, high_usd, low_usd, close_usd = (p or Decimal(0) for p in prices)
            volume = _decimal(row["Volume"])
            bars.append(
                Bar(
                    day=stamp.date(),
                    open_usd=open_usd,
                    high_usd=high_usd,
                    low_usd=low_usd,
                    close_usd=close_usd,
                    volume=int(volume) if volume is not None else 0,
                )
            )
        return tuple(bars[-days:])

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        symbol = symbol.strip().upper()
        result = await self._run(
            symbol, "bars", lambda: self._history_bars(symbol, days)
        )
        if isinstance(result, Unavailable):
            return result
        if not result:
            return Unavailable(reason="no price history", source=_SOURCE)
        return Bars(symbol=symbol, bars=result, as_of=self._clock.now(), source=_SOURCE)

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        recent = await self.bars(symbol, days=2)
        if isinstance(recent, Unavailable):
            return recent
        last = recent.bars[-1]
        change = None
        if len(recent.bars) > 1 and recent.bars[-2].close_usd:
            previous = recent.bars[-2].close_usd
            change = (last.close_usd - previous) / previous
        return QuoteSnapshot(
            symbol=recent.symbol,
            price_usd=last.close_usd,
            change_pct=change,
            volume=last.volume,
            as_of=self._clock.now(),
            source=_SOURCE,
        )

    async def fundamentals(self, symbol: str) -> Fundamentals | Unavailable:
        symbol = symbol.strip().upper()
        info = await self._run(
            symbol, "fundamentals", lambda: self._ticker(symbol).info
        )
        if isinstance(info, Unavailable):
            return info
        if not info:
            return Unavailable(reason="no fundamentals", source=_SOURCE)
        return Fundamentals(
            symbol=symbol,
            market_cap_usd=_decimal(info.get("marketCap")),
            trailing_pe=_decimal(info.get("trailingPE")),
            forward_pe=_decimal(info.get("forwardPE")),
            revenue_growth=_decimal(info.get("revenueGrowth")),
            profit_margin=_decimal(info.get("profitMargins")),
            debt_to_equity=_decimal(info.get("debtToEquity")),
            sector=info.get("sector"),
            as_of=self._clock.now(),
            source=_SOURCE,
        )

    async def news(self, symbol: str, limit: int) -> News | Unavailable:
        symbol = symbol.strip().upper()
        raw = await self._run(symbol, "news", lambda: self._ticker(symbol).news)
        if isinstance(raw, Unavailable):
            return raw
        items: list[NewsItem] = []
        for entry in raw or []:
            item = _news_item(entry)
            if item is not None:
                items.append(item)
        items.sort(key=lambda item: item.published_at, reverse=True)
        return News(
            symbol=symbol,
            items=tuple(items[:limit]),
            as_of=self._clock.now(),
            source=_SOURCE,
        )

    async def next_earnings(self, symbol: str) -> date | Unavailable | None:
        """The next earnings date; None only when the lookup worked and found none."""
        symbol = symbol.strip().upper()
        calendar = await self._run(
            symbol, "calendar", lambda: self._ticker(symbol).calendar
        )
        if isinstance(calendar, Unavailable):
            return calendar
        if not isinstance(calendar, dict):
            return None
        dates = calendar.get("Earnings Date") or []
        upcoming = [d for d in dates if isinstance(d, date)]
        return min(upcoming) if upcoming else None


def _news_item(entry: dict[str, Any]) -> NewsItem | None:
    content = entry.get("content") or {}
    title = content.get("title")
    published = content.get("pubDate")
    if not title or not published:
        return None
    try:
        published_at = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return None
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=UTC)
    provider = content.get("provider") or {}
    link = content.get("canonicalUrl") or {}
    return NewsItem(
        id=str(entry.get("id") or content.get("id") or title),
        title=title,
        summary=content.get("summary") or content.get("description") or "",
        publisher=provider.get("displayName"),
        published_at=published_at.astimezone(UTC),
        url=link.get("url"),
    )
