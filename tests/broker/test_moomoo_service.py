"""The broker service running on the moomoo adapter (no OpenD: fake contexts)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import OrderStatus
from core.settings import BrokerSettings, RiskSettings, UniverseSettings
from mcp_servers.broker.moomoo import MoomooAdapter
from mcp_servers.broker.risk import RejectCode
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from tests.broker.test_moomoo_adapter import FakeTrade

NOW = datetime(2026, 11, 18, 20, 0, tzinfo=UTC)  # 15:00 in New York


class MovableQuote:
    def __init__(self) -> None:
        self.price = 180.0

    def get_market_snapshot(self, codes: list[str]) -> tuple[int, Any]:
        row = {
            "code": codes[0],
            "last_price": self.price,
            "update_time": "2026-11-18 15:00:00",  # New York time of NOW
            "suspension": False,
        }
        return 0, pd.DataFrame([row])

    def close(self) -> None:
        pass


async def _service(
    tmp_path: Path,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
    *,
    capital: str,
    earnings: Any = None,
) -> tuple[BrokerService, FakeTrade, MovableQuote, TradingStore]:
    store = await TradingStore.open(tmp_path / "trading.db")
    trade, quote = FakeTrade(), MovableQuote()
    clock = FixedClock(NOW)
    adapter = MoomooAdapter(
        quote_ctx_factory=lambda: quote,
        trade_ctx_factory=lambda: trade,
        store=store,
        capital_usd=Decimal(capital),
        clock=clock,
        earnings=earnings,
    )
    settings = broker_settings.model_copy(
        update={
            "adapter": "moomoo",
            "virtual_capital_usd": Decimal(capital),
            "moomoo": {"host": "127.0.0.1", "port": 11111, "trd_env": "SIMULATE"},
        }
    )
    service = BrokerService(
        adapter=adapter,
        store=store,
        calendar=TradingCalendar(),
        clock=clock,
        universe=universe,
        risk=risk,
        broker=settings,
        stop_file=tmp_path / "STOP",
    )
    return service, trade, quote, store


def _buy(qty: str) -> dict[str, object]:
    return {
        "decision_id": "m-1:NVDA",
        "symbol": "NVDA",
        "side": "buy",
        "qty": qty,
        "limit_price_usd": "180.50",
        "rating": "buy",
        "source": "execution",
    }


async def test_partial_fills_reach_the_ledger_before_the_order_ends(
    tmp_path: Path,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
) -> None:
    service, trade, _, store = await _service(
        tmp_path, universe, risk, broker_settings, capital="10000"
    )
    try:
        placed = await service.place_order(_buy("4"))
        assert placed.status is OrderStatus.SUBMITTED, placed.rejections
        trade.orders["1001"].update(
            order_status="FILLED_PART", dealt_qty=2.0, dealt_avg_price=180.0
        )
        await service.sync_orders()
        account = await service.get_account_view()
    finally:
        await store.close()
    assert [(p.symbol, p.qty) for p in account.positions] == [("NVDA", Decimal(2))]


async def test_halts_watch_ledger_equity_above_the_capital(
    tmp_path: Path,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
) -> None:
    service, trade, quote, store = await _service(
        tmp_path, universe, risk, broker_settings, capital="1000"
    )
    try:
        placed = await service.place_order(_buy("1"))
        assert placed.status is OrderStatus.SUBMITTED, placed.rejections
        trade.orders["1001"].update(
            order_status="FILLED_ALL", dealt_qty=1.0, dealt_avg_price=180.0
        )
        await service.sync_orders()
        quote.price = 500.0  # ledger equity 1320, above the 1000 capital
        status = await service.get_risk_status()
    finally:
        await store.close()
    assert status.peak_equity_usd == Decimal(1320)


async def test_earnings_lookup_failure_blocks_buys_not_sells(
    tmp_path: Path,
    universe: UniverseSettings,
    risk: RiskSettings,
    broker_settings: BrokerSettings,
) -> None:
    asked: list[str] = []

    async def broken(symbol: str) -> date | None:
        asked.append(symbol)
        raise ConnectionError("yahoo down")

    service, _trade, _, store = await _service(
        tmp_path, universe, risk, broker_settings, capital="10000", earnings=broken
    )
    try:
        buy = await service.place_order(_buy("1"))
        sell = await service.place_order(
            {**_buy("1"), "decision_id": "m-2:NVDA", "side": "sell", "rating": "sell"}
        )
    finally:
        await store.close()
    assert buy.status is OrderStatus.REJECTED
    assert buy.rejections[0].code is RejectCode.CONTEXT_UNAVAILABLE
    # The sell is refused for holding nothing, not for the missing earnings date.
    assert all(r.code is not RejectCode.CONTEXT_UNAVAILABLE for r in sell.rejections)
    assert asked == ["NVDA"]
