import asyncio
import logging
import socket
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest

from core.clock import FixedClock
from mcp_servers.data.fallback import FallbackQuotes
from mcp_servers.data.models import Bars, QuoteSnapshot, Unavailable
from mcp_servers.data.moomoo_source import (
    RET_ERROR,
    RET_OK,
    MoomooQuoteSource,
    default_context_factory,
    moomoo_console_to_stderr,
)

NOW = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)


class FakeContext:
    def __init__(self, *, ret: int = RET_OK, fail: bool = False) -> None:
        self.ret = ret
        self.fail = fail
        self.closed = False
        self.codes: list[str] = []
        self.kline_kwargs: dict[str, Any] = {}

    def get_market_snapshot(self, codes: list[str]) -> tuple[int, Any]:
        if self.fail:
            raise ConnectionError("OpenD not running")
        self.codes.extend(codes)
        if self.ret != RET_OK:
            return self.ret, "no quote right"
        frame = pd.DataFrame(
            [
                {
                    "code": codes[0],
                    "last_price": 181.5,
                    "prev_close_price": 180.0,
                    "volume": 12345,
                }
            ]
        )
        return RET_OK, frame

    def request_history_kline(self, code: str, **kwargs: Any) -> tuple[int, Any, Any]:
        if self.fail:
            raise ConnectionError("OpenD not running")
        self.kline_kwargs = kwargs
        frame = pd.DataFrame(
            [
                {
                    "time_key": "2026-11-17 00:00:00",
                    "open": 1.0,
                    "high": 2.0,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": 10,
                },
                {
                    "time_key": "2026-11-18 00:00:00",
                    "open": 1.5,
                    "high": 2.5,
                    "low": 1.0,
                    "close": 2.0,
                    "volume": 20,
                },
            ]
        )
        return self.ret, frame if self.ret == RET_OK else "error", None

    def close(self) -> None:
        self.closed = True


def _source(context: FakeContext) -> MoomooQuoteSource:
    return MoomooQuoteSource(context_factory=lambda: context, clock=FixedClock(NOW))


async def test_quote_converts_code_and_maps_snapshot() -> None:
    context = FakeContext()
    quote = await _source(context).quote("nvda")
    assert context.codes == ["US.NVDA"]
    assert isinstance(quote, QuoteSnapshot)
    assert quote.symbol == "NVDA"
    assert quote.price_usd == Decimal("181.5")
    assert quote.change_pct == (Decimal("181.5") - Decimal("180.0")) / Decimal("180.0")
    assert quote.source == "moomoo"


async def test_error_code_is_unavailable() -> None:
    quote = await _source(FakeContext(ret=RET_ERROR)).quote("NVDA")
    assert isinstance(quote, Unavailable)
    assert "no quote right" in quote.reason


async def test_connection_failure_is_unavailable() -> None:
    quote = await _source(FakeContext(fail=True)).quote("NVDA")
    assert isinstance(quote, Unavailable)
    assert quote.source == "moomoo"


async def test_bars_from_history_kline() -> None:
    bars = await _source(FakeContext()).bars("NVDA", days=2)
    assert isinstance(bars, Bars)
    assert [b.close_usd for b in bars.bars] == [Decimal("1.5"), Decimal("2.0")]


async def test_close_closes_context() -> None:
    context = FakeContext()
    source = _source(context)
    await source.quote("NVDA")
    await source.close()
    assert context.closed


class _Static:
    def __init__(self, answer: QuoteSnapshot | Unavailable) -> None:
        self.answer = answer

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        return self.answer

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        return Unavailable(reason="no bars", source="moomoo")


def _quote(source: str) -> QuoteSnapshot:
    return QuoteSnapshot(
        symbol="NVDA",
        price_usd=Decimal("1"),
        change_pct=None,
        volume=None,
        as_of=NOW,
        source=source,  # type: ignore[arg-type]
    )


async def test_fallback_uses_secondary_when_primary_unavailable() -> None:
    fallback = FallbackQuotes(
        _Static(Unavailable(reason="down", source="moomoo")),
        _Static(_quote("yfinance")),
    )
    quote = await fallback.quote("NVDA")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.source == "yfinance"


async def test_fallback_prefers_primary() -> None:
    fallback = FallbackQuotes(_Static(_quote("moomoo")), _Static(_quote("yfinance")))
    quote = await fallback.quote("NVDA")
    assert isinstance(quote, QuoteSnapshot)
    assert quote.source == "moomoo"


async def test_fallback_reports_both_failures() -> None:
    fallback = FallbackQuotes(
        _Static(Unavailable(reason="down", source="moomoo")),
        _Static(Unavailable(reason="rate limited", source="yfinance")),
    )
    result = await fallback.quote("NVDA")
    assert isinstance(result, Unavailable)
    assert "down" in result.reason
    assert "rate limited" in result.reason


def _closed_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_default_factory_refuses_fast_when_opend_is_down() -> None:
    create = default_context_factory("127.0.0.1", _closed_port(), connect_timeout_s=1)
    started = time.monotonic()
    with pytest.raises(ConnectionError, match="OpenD"):
        create()
    assert time.monotonic() - started < 2


async def test_hung_context_becomes_unavailable_after_timeout() -> None:
    def hang() -> Any:
        time.sleep(1)
        return FakeContext()

    source = MoomooQuoteSource(hang, clock=FixedClock(NOW), call_timeout_s=0.1)
    started = time.monotonic()
    quote = await source.quote("NVDA")
    assert isinstance(quote, Unavailable)
    assert "timed out" in quote.reason
    assert time.monotonic() - started < 0.5


def test_moomoo_console_log_goes_to_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    # stdout is the MCP stdio channel; SDK log lines there would corrupt it.
    console = logging.getLogger("FTConsoleLog")
    handler = logging.StreamHandler(sys.stdout)
    monkeypatch.setattr(console, "handlers", [handler])
    moomoo_console_to_stderr()
    assert handler.stream is sys.stderr


async def test_bars_ask_for_the_most_recent_window() -> None:
    # Without start/end the SDK starts a year back and pages forward.
    context = FakeContext()
    await _source(context).bars("NVDA", 30)
    kwargs = context.kline_kwargs
    assert kwargs["end"] == "2026-11-18"
    assert kwargs["start"] <= "2026-10-01"
    assert kwargs["max_count"] is None


async def test_hung_connect_fails_fast_afterwards_without_new_threads() -> None:
    calls = 0

    def hang() -> Any:
        nonlocal calls
        calls += 1
        time.sleep(1)
        return FakeContext()

    source = MoomooQuoteSource(hang, clock=FixedClock(NOW), call_timeout_s=0.1)
    await source.quote("NVDA")
    started = time.monotonic()
    answers = await asyncio.gather(*(source.quote("NVDA") for _ in range(20)))
    assert all(isinstance(a, Unavailable) for a in answers)
    assert "cooling down" in answers[0].reason  # type: ignore[union-attr]
    assert time.monotonic() - started < 0.2
    assert calls == 1


async def test_bad_snapshot_row_is_unavailable() -> None:
    class NoVolume(FakeContext):
        def get_market_snapshot(self, codes: list[str]) -> tuple[int, Any]:
            return RET_OK, pd.DataFrame([{"last_price": 1.0, "prev_close_price": 1.0}])

    quote = await _source(NoVolume()).quote("NVDA")
    assert isinstance(quote, Unavailable)


async def test_fallback_survives_a_source_that_raises() -> None:
    class Raising:
        async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
            raise RuntimeError("boom")

        async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
            raise RuntimeError("boom")

    good = _quote("yfinance")
    assert await FallbackQuotes(Raising(), _Static(good)).quote("NVDA") == good
    bars = await FallbackQuotes(Raising()).bars("NVDA", 5)
    assert isinstance(bars, Unavailable)
    assert "boom" in bars.reason
