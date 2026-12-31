"""The execution role: fixed code that turns a final decision into an order.

It reads only the decision's rating and target weight, never free text. The
rating sets the ceiling; the LLM's or the user's target weight
can only lower it. Hold and Review never trade.
"""

from dataclasses import dataclass
from decimal import Decimal

from core.domain import AssetClass, Rating, Side
from core.settings import RiskSettings, UniverseSettings
from meeting.broker_gateway import AccountInfo, BrokerGateway, OrderOutcome
from meeting.decisions import TradeDecision
from sizing.orders import plan_order
from sizing.targets import max_weight_pct, target_weight_pct

_CENT = Decimal("0.01")
_NO_TRADE_RATINGS = (Rating.HOLD, Rating.REVIEW)
_BUYING_RATINGS = (Rating.BUY, Rating.OVERWEIGHT)
_SELLING_RATINGS = (Rating.UNDERWEIGHT, Rating.SELL)


@dataclass(frozen=True)
class PreparedOrder:
    symbol: str
    side: Side
    qty: Decimal
    limit_price_usd: Decimal
    rating: Rating


def prepare_order(
    decision: TradeDecision,
    account: AccountInfo,
    quote_usd: Decimal,
    *,
    universe: UniverseSettings,
    risk: RiskSettings,
    allow_fractional_shares: bool,
) -> PreparedOrder | None:
    """The order that carries out ``decision``, or None if nothing should trade."""
    if decision.rating in _NO_TRADE_RATINGS:
        return None
    asset_class = universe.asset_class(decision.symbol) or AssetClass.STOCK
    equity_usd = account.effective_equity_usd
    held = account.position(decision.symbol)
    current_qty = Decimal(0) if held is None else held.qty
    current_weight = (
        current_qty * quote_usd / equity_usd if equity_usd > 0 else Decimal(0)
    )
    ceiling = target_weight_pct(
        decision.rating, max_weight_pct(asset_class, risk), current_weight
    )
    weight = decision.target_weight()
    if decision.rating is Rating.UNDERWEIGHT and weight <= 0:
        # A zero weight comes from a Hold fallback or a rating change,
        # not a wish to liquidate; only SELL empties the position.
        target = ceiling
    else:
        target = min(ceiling, weight)
    plan = plan_order(
        current_qty=current_qty,
        price_usd=quote_usd,
        avg_cost_usd=None if held is None else held.avg_cost_usd,
        target_weight_pct=target,
        equity_usd=equity_usd,
        risk=risk,
        allow_fractional_shares=allow_fractional_shares,
    )
    if plan is None:
        return None
    if (plan.side is Side.SELL and decision.rating in _BUYING_RATINGS) or (
        plan.side is Side.BUY and decision.rating in _SELLING_RATINGS
    ):
        # A bullish rating never sells and a bearish one never buys, whatever
        # weight the model or a user change left behind (final review C2).
        return None
    # The session rules table will choose prices per session;
    # until then the limit is the latest quote.
    return PreparedOrder(
        symbol=decision.symbol,
        side=plan.side,
        qty=plan.qty,
        limit_price_usd=quote_usd.quantize(_CENT),
        rating=decision.rating,
    )


async def send_order(
    gateway: BrokerGateway, decision_id: str, order: PreparedOrder
) -> OrderOutcome:
    return await gateway.place_order(
        decision_id=decision_id,
        symbol=order.symbol,
        side=order.side,
        qty=order.qty,
        limit_price_usd=order.limit_price_usd,
        rating=order.rating,
    )


async def execute_decision(
    gateway: BrokerGateway,
    decision: TradeDecision,
    decision_id: str,
    *,
    universe: UniverseSettings,
    risk: RiskSettings,
    allow_fractional_shares: bool,
) -> OrderOutcome | None:
    """Size and send the order for ``decision``; None when there is nothing to do."""
    if decision.rating in _NO_TRADE_RATINGS:
        return None
    quote_usd = await gateway.get_quote(decision.symbol)
    if quote_usd is None:
        return OrderOutcome(None, "rejected", (f"no quote for {decision.symbol}",))
    account = await gateway.get_account()
    order = prepare_order(
        decision,
        account,
        quote_usd,
        universe=universe,
        risk=risk,
        allow_fractional_shares=allow_fractional_shares,
    )
    if order is None:
        return None
    return await send_order(gateway, decision_id, order)
