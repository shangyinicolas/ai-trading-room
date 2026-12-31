"""The core ETF beside the stocks: its own cap, and no part in the breakers."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from core.domain import OrderStatus, Rating, Side
from core.settings import CoreEtfSettings, RiskSettings, UniverseSettings
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.risk import RejectCode, RiskContext, evaluate_order
from tests.broker.conftest import (
    ContextFactory,
    ServiceFactory,
    make_intent,
    pending,
    position,
)
from tests.broker.test_service import order, reject_codes

PRICES = {"SPYM": "80"}


@pytest.fixture
def universe(universe: UniverseSettings) -> UniverseSettings:
    return universe.model_copy(update={"core": CoreEtfSettings(enabled=True)})


def _codes(ctx: RiskContext, **intent: Any) -> set[RejectCode]:
    decision = evaluate_order(make_intent(**intent), ctx)
    return {r.code for r in decision.rejections}


def _core(qty: str) -> dict[str, Any]:
    return {
        "symbol": "SPYM",
        "qty": qty,
        "limit": "80",
        "rating": Rating.OVERWEIGHT,
    }


def test_the_core_etf_has_its_own_cap(make_context: ContextFactory) -> None:
    ctx = make_context(prices=PRICES)
    assert _codes(ctx, **_core("50")) == set()  # exactly 40%
    assert _codes(ctx, **_core("51")) == {RejectCode.POSITION_CAP}


def test_it_may_be_added_to_below_cost_and_takes_no_slot(
    make_context: ContextFactory,
) -> None:
    held = tuple(
        position(s, "1", "100") for s in ("AAPL", "MSFT", "NVDA", "SPY", "QQQ")
    )
    core = position("SPYM", "10", "90")
    ctx = make_context(cash="7000", positions=(*held, core), prices=PRICES)
    assert _codes(ctx, **_core("5")) == set()
    four = make_context(cash="7000", positions=(*held[:4], core), prices=PRICES)
    assert _codes(four, symbol="QQQ", limit="610") == set()


def test_stocks_together_are_capped_without_the_core(
    make_context: ContextFactory, risk: RiskSettings
) -> None:
    half = risk.model_copy(update={"stocks_total_max_pct": Decimal("0.50")})
    ctx = make_context(
        cash="2700",
        positions=(
            position("SPYM", "40", "80"),
            position("AAPL", "8", "200"),
            position("MSFT", "3", "400"),
        ),
        prices=PRICES,
        risk_settings=half,
    )  # stocks 3280 + 1000 pending of 9180
    waiting = replace(ctx, pending_orders=(pending("SPY", Side.BUY, "1", "680"),))
    assert _codes(ctx, qty="5") == set()
    assert _codes(waiting, qty="5") == {RejectCode.STOCKS_TOTAL_CAP}


async def test_a_falling_core_etf_does_not_trip_the_breakers(
    make_service: ServiceFactory, adapter: FakeAdapter
) -> None:
    service = await make_service()
    adapter.set_quote("SPYM", Decimal("80"))
    bought = await service.place_order(
        order(symbol="SPYM", qty="50", limit_price_usd="80", rating="overweight")
    )
    assert bought.status is OrderStatus.FILLED, reject_codes(bought)
    before = await service.get_risk_status()
    adapter.set_quote("SPYM", Decimal("50"))  # 15% off the whole account
    after = await service.get_risk_status()
    assert not after.is_drawdown_halted
    assert not after.is_daily_loss_halted
    assert after.peak_equity_usd == before.peak_equity_usd

    sold = await service.place_order(
        order(
            decision_id="d-2",
            symbol="SPYM",
            side="sell",
            qty="50",
            limit_price_usd="50",
            rating="underweight",
        )
    )
    assert sold.status is OrderStatus.FILLED, reject_codes(sold)
    assert not (await service.get_risk_status()).is_drawdown_halted


async def test_a_falling_stock_still_trips_them(
    make_service: ServiceFactory, adapter: FakeAdapter
) -> None:
    service = await make_service()
    await service.place_order(order(qty="11"))
    adapter.set_quote("NVDA", Decimal("80"))
    assert (await service.get_risk_status()).is_drawdown_halted
