"""An underweight decision with no weight halves the position."""

from decimal import Decimal

from core.domain import Rating, Side
from core.settings import RiskSettings, UniverseSettings
from meeting.broker_gateway import AccountInfo, PositionInfo
from meeting.decisions import (
    Modification,
    ModificationField,
    TradeDecision,
    apply_modification,
    clamp_to_trader,
    hold_decision,
)
from meeting.execution import prepare_order

PRICE = Decimal(180)


def _account() -> AccountInfo:
    held = PositionInfo(
        symbol="NVDA",
        qty=Decimal(30),
        avg_cost_usd=Decimal(150),
        price_usd=PRICE,
        weight_pct=Decimal("0.54"),
    )
    return AccountInfo(
        cash_usd=Decimal(4600),
        equity_usd=Decimal(10000),
        effective_equity_usd=Decimal(10000),
        positions=(held,),
    )


def _decision(rating: Rating, weight: str) -> TradeDecision:
    return TradeDecision(
        symbol="NVDA",
        rating=rating,
        target_weight_pct=weight,
        rationale="test",
        confidence="0.5",
    )


def _sell_qty(
    made: TradeDecision, universe: UniverseSettings, risk: RiskSettings
) -> Decimal:
    order = prepare_order(
        made,
        _account(),
        PRICE,
        universe=universe,
        risk=risk,
        allow_fractional_shares=False,
    )
    assert order is not None
    assert order.side is Side.SELL
    return order.qty


def test_underweight_with_zero_weight_sells_half(
    universe: UniverseSettings, risk: RiskSettings
) -> None:
    assert _sell_qty(_decision(Rating.UNDERWEIGHT, "0"), universe, risk) == 15


def test_pm_underweight_after_trader_fallback_sells_half(
    universe: UniverseSettings, risk: RiskSettings
) -> None:
    final, _ = clamp_to_trader(
        hold_decision("NVDA", "trader failed"), _decision(Rating.UNDERWEIGHT, "0.09")
    )
    assert _sell_qty(final, universe, risk) == 15


def test_user_change_hold_zero_to_underweight_sells_half(
    universe: UniverseSettings, risk: RiskSettings
) -> None:
    final = apply_modification(
        hold_decision("NVDA", "x"),
        Modification(
            symbol="NVDA", field=ModificationField.RATING, value="underweight"
        ),
    )
    assert final is not None
    assert _sell_qty(final, universe, risk) == 15


def test_sell_with_zero_weight_still_liquidates(
    universe: UniverseSettings, risk: RiskSettings
) -> None:
    assert _sell_qty(_decision(Rating.SELL, "0"), universe, risk) == 30
