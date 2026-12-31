"""Turn a target weight into an order."""

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from core.domain import Side
from core.settings import RiskSettings

FRACTIONAL_STEP = Decimal("0.0001")
WHOLE_STEP = Decimal(1)


@dataclass(frozen=True)
class OrderPlan:
    side: Side
    qty: Decimal


def effective_equity_usd(
    account_equity_usd: Decimal, virtual_capital_usd: Decimal | None
) -> Decimal:
    """Equity used for sizing: the account, capped at the virtual capital."""
    if virtual_capital_usd is None:
        return account_equity_usd
    return min(account_equity_usd, virtual_capital_usd)


def plan_order(
    *,
    current_qty: Decimal,
    price_usd: Decimal,
    avg_cost_usd: Decimal | None,
    target_weight_pct: Decimal,
    equity_usd: Decimal,
    risk: RiskSettings,
    allow_fractional_shares: bool,
) -> OrderPlan | None:
    """Order that moves the position toward ``target_weight_pct``, or None."""
    if target_weight_pct == 0 and current_qty > 0:
        return OrderPlan(Side.SELL, current_qty)

    delta_usd = target_weight_pct * equity_usd - current_qty * price_usd
    if abs(delta_usd) < risk.rebalance_min_delta_pct * equity_usd:
        return None
    side = Side.BUY if delta_usd > 0 else Side.SELL
    if side is Side.BUY and avg_cost_usd is not None and price_usd < avg_cost_usd:
        return None

    step = FRACTIONAL_STEP if allow_fractional_shares else WHOLE_STEP
    qty = (abs(delta_usd) / price_usd).quantize(step, rounding=ROUND_DOWN)
    if side is Side.SELL:
        qty = min(qty, current_qty)
    if qty <= 0:
        return None
    return OrderPlan(side, qty)
