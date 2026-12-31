import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pandas as pd

from core.clock import FixedClock
from mcp_servers.data.models import Bars, Fundamentals, News, QuoteSnapshot, Unavailable
from mcp_servers.data.yfinance_source import YFinanceSource

NOW = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)


def _history(closes: list[float]) -> pd.DataFrame:
    index = pd.date_range(
        "2026-11-10", periods=len(closes), freq="D", tz="America/New_York"
    )
    return pd.DataFrame(
        {
            "Open": closes,
            "High": [c + 1 for c in closes],
            "Low": [c - 1 for c in closes],
            "Close": closes,
            "Volume": [1000] * len(closes),
        },
        index=index,
    )


class FakeTicker:
    def __init__(
        self, symbol: str, *, history: pd.DataFrame | None = None, fail: bool = False
    ) -> None:
        self.symbol = symbol
        self._history = (
            history if history is not None else _history([170.0, 175.5, 180.25])
        )
        self._fail = fail
        self.info: dict[str, Any] = {
            "marketCap": 4_400_000_000_000,
            "trailingPE": 52.3,
            "forwardPE": 31.1,
            "revenueGrowth": 0.62,
            "profitMargins": 0.55,
            "debtToEquity": 12.5,
            "sector": "Technology",
        }
        self.news = [
            {
                "id": "a",
                "content": {
                    "title": "Older",
                    "summary": "s1",
                    "pubDate": "2026-11-16T10:00:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": "https://x/a"},
                },
            },
            {
                "id": "b",
                "content": {
                    "title": "Newer",
                    "summary": "s2",
                    "pubDate": "2026-11-18T09:30:00Z",
                    "provider": {"displayName": "AP"},
                    "canonicalUrl": {"url": "https://x/b"},
                },
            },
            {"id": "c", "content": {"title": "Broken"}},
        ]
        self.calendar = {"Earnings Date": [date(2026, 11, 25)]}

    def history(self, period: str = "1mo", interval: str = "1d") -> pd.DataFrame:
        if self._fail:
            raise ConnectionError("yahoo is down")
        return self._history


def _source(**kwargs: Any) -> YFinanceSource:
    return YFinanceSource(
        ticker_factory=lambda symbol: FakeTicker(symbol, **kwargs),
        clock=FixedClock(NOW),
    )


async def test_quote_uses_last_close_and_change() -> None:
    quote = await _source().quote("nvda")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.symbol == "NVDA"
    assert quote.price_usd == Decimal("180.25")
    assert quote.change_pct == (Decimal("180.25") - Decimal("175.5")) / Decimal("175.5")
    assert quote.source == "yfinance"
    assert quote.as_of == NOW


async def test_bars_map_columns() -> None:
    bars = await _source().bars("NVDA", days=3)
    assert isinstance(bars, Bars)
    assert [b.close_usd for b in bars.bars] == [
        Decimal("170.0"),
        Decimal("175.5"),
        Decimal("180.25"),
    ]
    assert bars.bars[0].day == date(2026, 11, 10)


async def test_empty_history_is_unavailable() -> None:
    result = await _source(history=pd.DataFrame()).quote("NVDA")
    assert isinstance(result, Unavailable)
    assert result.source == "yfinance"


async def test_exception_is_unavailable() -> None:
    result = await _source(fail=True).bars("NVDA", days=5)
    assert isinstance(result, Unavailable)
    assert "yahoo is down" in result.reason


async def test_fundamentals_map_info() -> None:
    data = await _source().fundamentals("NVDA")
    assert isinstance(data, Fundamentals)
    assert data.trailing_pe == Decimal("52.3")
    assert data.revenue_growth == Decimal("0.62")
    assert data.sector == "Technology"


async def test_news_newest_first_skips_broken_items() -> None:
    news = await _source().news("NVDA", limit=5)
    assert isinstance(news, News)
    assert [item.title for item in news.items] == ["Newer", "Older"]
    assert news.items[0].published_at == datetime(2026, 11, 18, 9, 30, tzinfo=UTC)
    assert news.items[0].publisher == "AP"


async def test_news_limit() -> None:
    news = await _source().news("NVDA", limit=1)
    assert isinstance(news, News)
    assert len(news.items) == 1


async def test_next_earnings() -> None:
    assert await _source().next_earnings("NVDA") == date(2026, 11, 25)


async def test_rows_without_prices_are_skipped_not_zeroed() -> None:
    history = _history([170.0, 175.5, 180.25])
    history.iloc[-1, history.columns.get_loc("Close")] = float("nan")
    quote = await _source(history=history).quote("NVDA")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.price_usd == Decimal("175.5")


async def test_only_unpriced_rows_is_unavailable() -> None:
    history = _history([170.0])
    history["Close"] = float("nan")
    assert isinstance(await _source(history=history).quote("NVDA"), Unavailable)


async def test_slow_yahoo_call_times_out() -> None:
    class Slow(FakeTicker):
        def history(self, period: str = "1mo", interval: str = "1d") -> pd.DataFrame:
            time.sleep(0.5)
            return super().history(period, interval)

    source = YFinanceSource(
        ticker_factory=lambda symbol: Slow(symbol),
        clock=FixedClock(NOW),
        call_timeout_s=0.05,
    )
    bars = await source.bars("NVDA", 3)
    assert isinstance(bars, Unavailable)
    assert "timed out" in bars.reason


async def test_failed_earnings_lookup_is_unavailable_not_none() -> None:
    class NoCalendar(FakeTicker):
        @property
        def calendar(self) -> dict[str, Any]:  # type: ignore[override]
            raise ConnectionError("yahoo is down")

        @calendar.setter
        def calendar(self, value: dict[str, Any]) -> None:
            pass

    source = YFinanceSource(
        ticker_factory=lambda symbol: NoCalendar(symbol), clock=FixedClock(NOW)
    )
    assert isinstance(await source.next_earnings("NVDA"), Unavailable)
