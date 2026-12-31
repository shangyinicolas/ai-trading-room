"""Batched, briefly cached moomoo quotes (60 snapshot requests per 30 s limit)."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from core.clock import FixedClock
from mcp_servers.broker.moomoo import MoomooAdapter
from mcp_servers.broker.store import TradingStore

NOW = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)  # 10:00 in New York


class CountingQuote:
    """Answers every code in a request; can refuse like the rate limit does."""

    def __init__(self) -> None:
        self.requests: list[list[str]] = []
        self.price = 100.0
        self.refuse = False
        self.skip_in_batch: set[str] = set()

    def get_market_snapshot(self, codes: list[str]) -> tuple[int, Any]:
        self.requests.append(list(codes))
        if self.refuse:
            return -1, "snapshot rate limit: at most 60 per 30 s"
        answered = [c for c in codes if len(codes) == 1 or c not in self.skip_in_batch]
        rows = [
            {
                "code": code,
                "last_price": self.price,
                "update_time": "2026-11-18 09:59:30",
                "suspension": False,
            }
            for code in answered
        ]
        return 0, pd.DataFrame(rows)

    def close(self) -> None:
        pass


def _adapter(
    store: TradingStore, quote: CountingQuote, clock: FixedClock, cache_s: float
) -> MoomooAdapter:
    return MoomooAdapter(
        quote_ctx_factory=lambda: quote,
        trade_ctx_factory=lambda: None,
        store=store,
        capital_usd=None,
        clock=clock,
        quote_cache_s=cache_s,
    )


async def test_holdings_are_fetched_in_one_request(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    quote, clock = CountingQuote(), FixedClock(NOW)
    try:
        adapter = _adapter(store, quote, clock, 5)
        symbols = ["CMCSA", "MSI", "NUE", "VST"]
        for symbol in symbols:  # first round: each symbol is new
            await adapter.get_quote(symbol)
        first = len(quote.requests)
        clock.advance(15)  # the next poll round, cache expired
        quotes = [await adapter.get_quote(symbol) for symbol in symbols]
    finally:
        await store.close()
    assert all(q is not None for q in quotes)
    assert len(quote.requests) == first + 1
    assert sorted(quote.requests[-1]) == [f"US.{s}" for s in sorted(symbols)]


async def test_cache_reuses_a_fresh_quote(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    quote, clock = CountingQuote(), FixedClock(NOW)
    try:
        adapter = _adapter(store, quote, clock, 5)
        await adapter.get_quote("NVDA")
        quote.price = 120.0
        clock.advance(3)
        cached = await adapter.get_quote("NVDA")
        clock.advance(3)
        fresh = await adapter.get_quote("NVDA")
    finally:
        await store.close()
    assert cached is not None
    assert cached.price_usd == Decimal(100)
    assert fresh is not None
    assert fresh.price_usd == Decimal(120)


async def test_refused_request_falls_back_to_a_recent_quote(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    quote, clock = CountingQuote(), FixedClock(NOW)
    try:
        adapter = _adapter(store, quote, clock, 5)
        first = await adapter.get_quote("NVDA")
        quote.refuse = True
        clock.advance(30)
        recent = await adapter.get_quote("NVDA")
        clock.advance(60)
        too_old = await adapter.get_quote("NVDA")
    finally:
        await store.close()
    assert first is not None
    assert recent == first  # same price and the snapshot's own time
    assert too_old is None


async def test_symbol_missing_from_batch_is_fetched_alone(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    quote, clock = CountingQuote(), FixedClock(NOW)
    try:
        adapter = _adapter(store, quote, clock, 5)
        await adapter.get_quote("BBB")
        quote.skip_in_batch = {"US.AAA"}
        quote.requests.clear()
        got = await adapter.get_quote("AAA")  # batch [AAA, BBB] omits AAA
    finally:
        await store.close()
    assert got is not None
    assert quote.requests == [["US.AAA", "US.BBB"], ["US.AAA"]]


async def test_no_cache_keeps_one_request_per_quote(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    quote, clock = CountingQuote(), FixedClock(NOW)
    try:
        adapter = _adapter(store, quote, clock, 0)
        await adapter.get_quote("NVDA")
        await adapter.get_quote("NVDA")
    finally:
        await store.close()
    assert quote.requests == [["US.NVDA"], ["US.NVDA"]]
