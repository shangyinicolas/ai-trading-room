from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from core.domain import Position, Side
from mcp_servers.broker.ledger import virtual_account
from mcp_servers.broker.store import Trade

T0 = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)
CAPITAL = Decimal(1000)


def _t(
    side: Side, qty: str, price: str, minutes: int = 0, symbol: str = "NVDA"
) -> Trade:
    return Trade(
        symbol, side, Decimal(qty), Decimal(price), T0 + timedelta(minutes=minutes)
    )


def test_empty_ledger_is_all_cash() -> None:
    account = virtual_account(CAPITAL, [])
    assert account.cash_usd == CAPITAL
    assert account.positions == ()


def test_buys_average_the_cost() -> None:
    account = virtual_account(
        CAPITAL, [_t(Side.BUY, "2", "100"), _t(Side.BUY, "2", "110", 1)]
    )
    assert account.cash_usd == Decimal(580)
    assert account.positions == (Position("NVDA", Decimal(4), Decimal(105)),)


def test_sell_realizes_and_keeps_average() -> None:
    account = virtual_account(
        CAPITAL,
        [_t(Side.BUY, "4", "100"), _t(Side.SELL, "1", "120", 1)],
    )
    assert account.cash_usd == Decimal(720)
    assert account.positions == (Position("NVDA", Decimal(3), Decimal(100)),)


def test_oversell_is_capped_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    account = virtual_account(
        CAPITAL, [_t(Side.BUY, "1", "100"), _t(Side.SELL, "3", "100", 1)]
    )
    assert account.cash_usd == CAPITAL
    assert account.positions == ()
    assert "more than" in caplog.text


def test_round_trip_closes_position() -> None:
    account = virtual_account(
        CAPITAL,
        [
            _t(Side.BUY, "2", "100"),
            _t(Side.BUY, "1", "50", 1, symbol="SH"),
            _t(Side.SELL, "2", "90", 2),
        ],
    )
    assert account.cash_usd == Decimal(930)
    assert account.positions == (Position("SH", Decimal(1), Decimal(50)),)
