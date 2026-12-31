"""The moomoo adapter without a virtual capital: the whole account, and the
cash-flow query (fake trade context; no OpenD)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from core.clock import FixedClock
from core.domain import Position
from mcp_servers.broker.moomoo import MoomooAdapter, MoomooError
from mcp_servers.broker.store import TradingStore

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
DAY = date(2026, 12, 18)


class AccountTrade:
    """A trade context with an account, positions and a cash-flow statement."""

    def __init__(self) -> None:
        self.total_assets: dict[str, Any] = {"USD": 1000.0, "AUD": 1500.0}
        self.positions: list[dict[str, Any]] = []
        self.flows: list[dict[str, Any]] = []
        self.accinfo_calls: list[dict[str, Any]] = []
        self.position_calls: list[dict[str, Any]] = []
        self.flow_calls: list[dict[str, Any]] = []

    def accinfo_query(self, **kwargs: Any) -> tuple[int, Any]:
        self.accinfo_calls.append(kwargs)
        total = self.total_assets[kwargs["currency"]]
        return 0, pd.DataFrame([{"total_assets": total, "cash": 0.0}])

    def position_list_query(self, **kwargs: Any) -> tuple[int, Any]:
        self.position_calls.append(kwargs)
        return 0, pd.DataFrame(self.positions)

    def get_acc_cash_flow(self, **kwargs: Any) -> tuple[int, Any]:
        self.flow_calls.append(kwargs)
        return 0, pd.DataFrame(self.flows)

    def close(self) -> None:
        pass


def _row(code: str, qty: float, cost: float, value: float) -> dict[str, Any]:
    return {"code": code, "qty": qty, "average_cost": cost, "market_val": value}


def _flow(flow_id: int, kind: str, amount: float, currency: str) -> dict[str, Any]:
    return {
        "cashflow_id": flow_id,
        "cashflow_type": kind,
        "cashflow_amount": amount,
        "cashflow_direction": "IN" if amount > 0 else "OUT",
        "currency": currency,
    }


async def _adapter(
    tmp_path: Path, trade: AccountTrade, clock: FixedClock, env: str = "SIMULATE"
) -> tuple[MoomooAdapter, TradingStore]:
    store = await TradingStore.open(tmp_path / "t.db")
    adapter = MoomooAdapter(
        quote_ctx_factory=lambda: None,
        trade_ctx_factory=lambda: trade,
        store=store,
        capital_usd=None,
        clock=clock,
        trd_env=env,
    )
    return adapter, store


async def test_whole_account_cash_is_the_rest_of_total_assets(tmp_path: Path) -> None:
    trade = AccountTrade()
    trade.positions = [
        _row("US.NVDA", 2, 170.0, 360.0),
        _row("US.NVDA", 1, 200.0, 180.0),
        _row("HK.00700", 100, 1.0, 999.0),
    ]
    adapter, store = await _adapter(tmp_path, trade, FixedClock(NOW))
    try:
        account = await adapter.get_account()
    finally:
        await adapter.close()
        await store.close()
    assert account.cash_usd == Decimal(460)
    assert account.positions == (Position("NVDA", Decimal(3), Decimal(180)),)
    assert trade.accinfo_calls[0]["currency"] == "USD"
    assert trade.accinfo_calls[0]["trd_env"] == "SIMULATE"


async def test_an_unreadable_total_fails_closed(tmp_path: Path) -> None:
    trade = AccountTrade()
    trade.total_assets["USD"] = "N/A"
    adapter, store = await _adapter(tmp_path, trade, FixedClock(NOW))
    try:
        with pytest.raises(MoomooError, match="total_assets"):
            await adapter.get_account()
    finally:
        await adapter.close()
        await store.close()


async def test_account_queries_refresh_from_moomoo_at_most_every_six_seconds(
    tmp_path: Path,
) -> None:
    trade, clock = AccountTrade(), FixedClock(NOW)
    adapter, store = await _adapter(tmp_path, trade, clock)
    try:
        await adapter.get_account()
        clock.advance(3)
        await adapter.get_account()
        clock.advance(3)
        await adapter.get_account()
    finally:
        await adapter.close()
        await store.close()
    assert [c["refresh_cache"] for c in trade.accinfo_calls] == [True, False, True]
    assert [c["refresh_cache"] for c in trade.position_calls] == [True, False, True]


async def test_paper_account_reports_no_cash_flows_without_asking(
    tmp_path: Path,
) -> None:
    trade = AccountTrade()
    adapter, store = await _adapter(tmp_path, trade, FixedClock(NOW))
    try:
        assert await adapter.list_cash_flows(DAY) is None
    finally:
        await adapter.close()
        await store.close()
    assert trade.flow_calls == []


async def test_real_account_keeps_only_deposits_and_withdrawals_in_usd(
    tmp_path: Path,
) -> None:
    trade = AccountTrade()
    trade.flows = [
        _flow(1, "Deposit", 300.0, "AUD"),
        _flow(2, "Buy US Stock", -180.0, "USD"),
        _flow(3, "Dividend", 1.2, "USD"),
        _flow(4, "Withdrawal", -50.0, "USD"),
    ]
    adapter, store = await _adapter(tmp_path, trade, FixedClock(NOW), env="REAL")
    try:
        flows = await adapter.list_cash_flows(DAY)
    finally:
        await adapter.close()
        await store.close()
    assert flows is not None
    assert [(f.flow_id, f.amount_usd) for f in flows] == [
        ("moomoo:1", Decimal(200)),
        ("moomoo:4", Decimal(-50)),
    ]
    assert trade.flow_calls[0]["clearing_date"] == "2026-12-18"
    assert trade.flow_calls[0]["trd_env"] == "REAL"


async def test_a_currency_moomoo_cannot_convert_fails(tmp_path: Path) -> None:
    trade = AccountTrade()
    trade.total_assets["AUD"] = 1000.0  # display currency ignored
    trade.flows = [_flow(1, "Deposit", 300.0, "AUD")]
    adapter, store = await _adapter(tmp_path, trade, FixedClock(NOW), env="REAL")
    try:
        with pytest.raises(MoomooError, match="AUD"):
            await adapter.list_cash_flows(DAY)
    finally:
        await adapter.close()
        await store.close()
