from decimal import Decimal

from core.domain import Side
from core.settings import RiskSettings
from sizing.orders import OrderPlan, effective_equity_usd, plan_order

EQUITY = Decimal("10000")


def _plan(
    risk: RiskSettings,
    *,
    current_qty: str = "0",
    price: str = "100",
    avg_cost: str | None = None,
    target: str,
    fractional: bool = False,
) -> OrderPlan | None:
    return plan_order(
        current_qty=Decimal(current_qty),
        price_usd=Decimal(price),
        avg_cost_usd=None if avg_cost is None else Decimal(avg_cost),
        target_weight_pct=Decimal(target),
        equity_usd=EQUITY,
        risk=risk,
        allow_fractional_shares=fractional,
    )


def test_effective_equity_uses_smaller_of_actual_and_virtual() -> None:
    assert effective_equity_usd(Decimal("10000"), Decimal("650")) == Decimal("650")
    assert effective_equity_usd(Decimal("500"), Decimal("650")) == Decimal("500")
    assert effective_equity_usd(Decimal("500"), None) == Decimal("500")


def test_plan_order_buys_up_to_target(risk: RiskSettings) -> None:
    assert _plan(risk, target="0.20") == OrderPlan(Side.BUY, Decimal("20"))


def test_plan_order_skips_delta_below_two_percent(risk: RiskSettings) -> None:
    # Target 1990 USD vs nothing held: 1.99% of equity.
    assert _plan(risk, target="0.0199") is None


def test_plan_order_trades_at_exactly_two_percent_delta(risk: RiskSettings) -> None:
    assert _plan(risk, target="0.02") == OrderPlan(Side.BUY, Decimal("2"))


def test_plan_order_sells_down_to_target(risk: RiskSettings) -> None:
    plan = _plan(risk, current_qty="20", avg_cost="90", target="0.10")
    assert plan == OrderPlan(Side.SELL, Decimal("10"))


def test_plan_order_sell_rating_closes_small_position(risk: RiskSettings) -> None:
    # One share is 1% of equity, below the rebalance threshold, but Sell closes it.
    plan = _plan(risk, current_qty="1", avg_cost="90", target="0")
    assert plan == OrderPlan(Side.SELL, Decimal("1"))


def test_plan_order_refuses_to_add_to_losing_position(risk: RiskSettings) -> None:
    assert _plan(risk, current_qty="5", avg_cost="120", target="0.20") is None


def test_plan_order_whole_shares_rounds_down(risk: RiskSettings) -> None:
    assert _plan(risk, price="300", target="0.20") == OrderPlan(Side.BUY, Decimal("6"))


def test_plan_order_fractional_rounds_to_four_places(risk: RiskSettings) -> None:
    plan = _plan(risk, price="300", target="0.20", fractional=True)
    assert plan == OrderPlan(Side.BUY, Decimal("6.6666"))


def test_plan_order_returns_none_when_rounded_qty_is_zero(
    risk: RiskSettings,
) -> None:
    assert _plan(risk, price="5000", target="0.20") is None


def test_plan_order_never_sells_more_than_held(risk: RiskSettings) -> None:
    plan = _plan(risk, current_qty="2.5", avg_cost="90", target="0", fractional=True)
    assert plan == OrderPlan(Side.SELL, Decimal("2.5"))
