"""What the guard sells, as pure functions."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_DOWN, Decimal

from core.calendar import TradingCalendar
from guard.settings import GuardSettings
from guard.store import Lot

_CENT = Decimal("0.01")


@dataclass(frozen=True)
class Holding:
    symbol: str
    qty: Decimal
    avg_cost_usd: Decimal
    price_usd: Decimal | None
    value_usd: Decimal


@dataclass(frozen=True)
class SellAction:
    symbol: str
    qty: Decimal
    limit_usd: Decimal
    reason: str
    """stop, take, drawdown, inverse-expiry or inverse-excess."""
    decision_id: str


Plan = tuple[Decimal, Decimal]
"""(stop, target) of the meeting's entry plan."""


def _with_levels(
    lot: Lot, atr: Decimal | None, plan: Plan | None, settings: GuardSettings
) -> Lot:
    if atr is None:
        return Lot(lot.symbol, lot.avg_cost_usd, lot.first_seen, None, None, None)
    stop = lot.avg_cost_usd - settings.stop_atr * atr
    take = lot.avg_cost_usd + settings.take_atr * atr
    # The plan the meeting quoted is the plan the guard enforces; a fill that
    # already sits outside it (a gap through the stop or target) falls back to ATR.
    if plan is not None and plan[0] < lot.avg_cost_usd < plan[1]:
        stop, take = plan
    return Lot(
        symbol=lot.symbol,
        avg_cost_usd=lot.avg_cost_usd,
        first_seen=lot.first_seen,
        atr_usd=atr,
        stop_usd=stop,
        take_usd=take,
    )


def refresh_lots(
    holdings: Sequence[Holding],
    lots: Mapping[str, Lot],
    atrs: Mapping[str, Decimal | None],
    plans: Mapping[str, Plan | None],
    today: date,
    settings: GuardSettings,
) -> dict[str, Lot]:
    """The ledger for the current holdings.

    Levels are fixed when a position is first seen or its average cost changes
    (an add), so they never drift with later volatility; a partial sale keeps
    them. ``first_seen`` survives adds, so an inverse ETF's holding period
    counts from its first purchase.
    """
    fresh: dict[str, Lot] = {}
    for holding in holdings:
        known = lots.get(holding.symbol)
        atr = atrs.get(holding.symbol)
        if known is None or known.avg_cost_usd != holding.avg_cost_usd:
            first_seen = known.first_seen if known else today
            base = Lot(
                holding.symbol, holding.avg_cost_usd, first_seen, None, None, None
            )
            fresh[holding.symbol] = _with_levels(
                base, atr, plans.get(holding.symbol), settings
            )
        elif known.atr_usd is None and atr is not None:
            fresh[holding.symbol] = _with_levels(
                known, atr, plans.get(holding.symbol), settings
            )
        else:
            fresh[holding.symbol] = known
    return fresh


def _reason(
    holding: Holding,
    lot: Lot | None,
    is_inverse: bool,
    drawdown_halted: bool,
    today: date,
    calendar: TradingCalendar,
    settings: GuardSettings,
) -> str | None:
    price = holding.price_usd
    if drawdown_halted:
        return "drawdown"
    if lot is None or price is None:
        return None
    held_days = calendar.trading_days_after(lot.first_seen, today)
    if is_inverse and held_days >= settings.inverse_max_days:
        return "inverse-expiry"
    if lot.stop_usd is not None and price <= lot.stop_usd:
        return "stop"
    if lot.take_usd is not None and price >= lot.take_usd:
        return "take"
    return None


def _action(
    holding: Holding, qty: Decimal, reason: str, today: date, offset: Decimal
) -> SellAction:
    assert holding.price_usd is not None
    limit = (holding.price_usd * (1 - offset)).quantize(_CENT, rounding=ROUND_DOWN)
    return SellAction(
        symbol=holding.symbol,
        qty=qty,
        limit_usd=limit,
        reason=reason,
        decision_id=f"guard:{reason}:{holding.symbol}:{today.isoformat()}",
    )


def plan_sells(
    holdings: Sequence[Holding],
    lots: Mapping[str, Lot],
    *,
    inverse: Collection[str],
    drawdown_halted: bool,
    today: date,
    calendar: TradingCalendar,
    settings: GuardSettings,
    core: str | None = None,
) -> list[SellAction]:
    """At most one sell per symbol; a symbol without a quote gets none (the
    broker refuses unpriced orders), it is retried on the next tick. The ``core``
    ETF is never sold here: only its weekly review changes it."""
    actions: dict[str, SellAction] = {}
    for holding in holdings:
        if holding.qty <= 0 or holding.price_usd is None or holding.symbol == core:
            continue
        reason = _reason(
            holding,
            lots.get(holding.symbol),
            holding.symbol in inverse,
            drawdown_halted,
            today,
            calendar,
            settings,
        )
        if reason is not None:
            actions[holding.symbol] = _action(
                holding, holding.qty, reason, today, settings.sell_offset_pct
            )
    # Decisions 23: inverse ETFs may not outweigh the longs; cut the excess.
    longs = sum((h.value_usd for h in holdings if h.symbol not in inverse), Decimal(0))
    shorts = sum((h.value_usd for h in holdings if h.symbol in inverse), Decimal(0))
    excess = shorts - longs
    for holding in sorted(holdings, key=lambda h: -h.value_usd):
        if excess <= 0:
            break
        if holding.symbol not in inverse or holding.symbol in actions:
            continue
        if holding.price_usd is None or holding.price_usd <= 0:
            continue
        qty = min(
            holding.qty,
            (excess / holding.price_usd).to_integral_value(rounding=ROUND_CEILING),
        )
        actions[holding.symbol] = _action(
            holding, qty, "inverse-excess", today, settings.sell_offset_pct
        )
        excess -= qty * holding.price_usd
    return [actions[h.symbol] for h in holdings if h.symbol in actions]
