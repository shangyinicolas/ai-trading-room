"""Profit and loss of the account and of each symbol."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from backend.portfolio import SymbolPnlOut, build_portfolio
from core.domain import Rating, Side
from meeting.broker_gateway import AccountInfo, BrokerGatewayError, PositionInfo
from tests.backend.harness import Backend, running_backend


def _fill(symbol: str, side: str, qty: str, price: str, day: int) -> dict[str, Any]:
    return {
        "order_id": f"{symbol}-{day}",
        "symbol": symbol,
        "side": side,
        "qty": qty,
        "price_usd": price,
        "filled_at": f"2026-11-{day:02d}T15:00:00Z",
    }


def _position(symbol: str, qty: str, cost: str, price: str) -> PositionInfo:
    return PositionInfo(
        symbol, Decimal(qty), Decimal(cost), Decimal(price), Decimal("0.1")
    )


def _account(equity: str, *positions: PositionInfo) -> AccountInfo:
    return AccountInfo(Decimal(500), Decimal(equity), Decimal(equity), positions)


def _row(rows: list[SymbolPnlOut], symbol: str) -> SymbolPnlOut:
    return next(row for row in rows if row.symbol == symbol)


def test_splits_the_result_and_finds_the_capital() -> None:
    # Started with 10,000. NVDA: buys 10 @ 100 and 10 @ 120 (average 110), sells
    # 5 @ 130 (+100), 15 left now at 105 (-75). AMD: 4 @ 50 sold at 40 (-40).
    # SPYM: 10 @ 80 now 84 (+40). Trading made +25, the models cost 5.
    out = build_portfolio(
        _account(
            "10025",
            _position("NVDA", "15", "110", "105"),
            _position("SPYM", "10", "80", "84"),
        ),
        [
            _fill("AMD", "sell", "4", "40", 7),
            _fill("NVDA", "buy", "10", "100", 2),
            _fill("NVDA", "buy", "10", "120", 3),
            _fill("NVDA", "sell", "5", "130", 4),
            _fill("AMD", "buy", "4.0", "50", 5),
            _fill("SPYM", "buy", "10", "80", 6),
        ],
        llm_cost_usd=Decimal(5),
        core_symbol="SPYM",
    )
    assert out.capital_usd == "10000.00"
    assert (out.realised_usd, out.unrealised_usd) == ("60.00", "-35.00")
    assert (out.net_usd, out.net_pct) == ("20.00", "0.0020")
    assert (out.stocks_usd, out.core_usd) == ("-15.00", "40.00")
    assert [row.symbol for row in out.holdings] == ["SPYM", "NVDA"]
    assert [row.symbol for row in out.closed] == ["AMD"]
    nvda = _row(out.holdings, "NVDA")
    assert (nvda.realised_usd, nvda.unrealised_usd) == ("100.00", "-75.00")
    assert (nvda.total_usd, nvda.total_pct) == ("25.00", "0.0114")
    assert nvda.unrealised_pct == "-0.0455"
    assert nvda.matches_fills
    assert [(t.side, t.realised_usd) for t in nvda.trades] == [
        ("sell", "100.00"),
        ("buy", None),
        ("buy", None),
    ]
    amd = out.closed[0]
    assert (amd.qty, amd.price_usd, amd.total_usd) == ("0", None, "-40.00")
    assert amd.matches_fills


def test_an_empty_account_has_no_result() -> None:
    out = build_portfolio(_account("0"), [], llm_cost_usd=Decimal(0), core_symbol=None)
    assert (out.net_usd, out.net_pct, out.core_usd) == ("0.00", None, None)
    assert out.holdings == out.closed == []


def test_marks_trades_made_outside_the_system() -> None:
    out = build_portfolio(
        _account(
            "1000",
            _position("HAND", "3", "10", "12"),
            _position("MORE", "9", "10", "10"),
        ),
        [
            _fill("MORE", "buy", "5", "10", 2),
            _fill("GONE", "buy", "2", "10", 3),
            _fill("OLD", "sell", "4", "10", 4),
        ],
        llm_cost_usd=Decimal(0),
        core_symbol=None,
    )
    hand = _row(out.holdings, "HAND")
    assert (hand.total_usd, hand.total_pct) == ("6.00", "0.2000")
    rows = [*out.holdings, *out.closed]
    assert [row.matches_fills for row in rows] == [False] * 4
    assert _row(out.closed, "OLD").trades[0].realised_usd is None


async def _get(backend: Backend, path: str) -> dict[str, Any]:
    client = await backend.logged_in()
    try:
        return (await client.get(path)).json()
    finally:
        await client.aclose()


async def test_page_and_top_bar_agree(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        async with backend.client() as anonymous:
            assert (await anonymous.get("/api/portfolio")).status_code == 401
        placed = await backend.meeting.trading.place_order(
            decision_id="d1",
            symbol="NVDA",
            side=Side.BUY,
            qty=Decimal(2),
            limit_price_usd=Decimal(180),
            rating=Rating.BUY,
        )
        assert placed.status == "filled", placed.reasons
        out = await _get(backend, "/api/portfolio")
        summary = await _get(backend, "/api/summary")
    assert out["available"] is True
    assert [row["symbol"] for row in out["holdings"]] == ["NVDA"]
    assert out["holdings"][0]["matches_fills"] is True
    assert Decimal(out["capital_usd"]) == Decimal(10000)
    assert summary["net_pnl_usd"] == out["net_usd"]
    assert summary["net_pnl_pct"] == out["net_pct"]


async def test_says_when_the_broker_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down() -> list[dict[str, Any]]:
        raise BrokerGatewayError("down")

    async with running_backend(tmp_path) as backend:
        monkeypatch.setattr(backend.services.readonly, "get_fills", down)
        out = await _get(backend, "/api/portfolio")
        summary = await _get(backend, "/api/summary")
    assert out["available"] is False
    assert out["net_usd"] is None
    assert summary["equity_usd"] == "10000"
    assert summary["net_pnl_usd"] is None
