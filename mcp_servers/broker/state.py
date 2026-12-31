"""Risk state kept by the broker gateway and its pure transitions.

The gateway owns these numbers and never trusts a caller's copy.
Fractions follow the settings convention: 0.02 is 2%.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from core.settings import RiskSettings


@dataclass(frozen=True)
class RiskState:
    trading_date: date
    day_baseline_equity_usd: Decimal
    peak_equity_usd: Decimal
    last_equity_usd: Decimal
    """Most recent equity observed; the next day's loss is measured from it."""
    opening_orders_today: int
    is_daily_loss_halted: bool
    is_drawdown_halted: bool


def initial_state(today: date, equity_usd: Decimal) -> RiskState:
    return RiskState(
        trading_date=today,
        day_baseline_equity_usd=equity_usd,
        peak_equity_usd=equity_usd,
        last_equity_usd=equity_usd,
        opening_orders_today=0,
        is_daily_loss_halted=False,
        is_drawdown_halted=False,
    )


def apply_equity(
    state: RiskState, today: date, equity_usd: Decimal, risk: RiskSettings
) -> RiskState:
    """Roll the day over if needed, track the peak and trip circuit breakers.

    Both halts are sticky: the daily one until the next New York date, the
    drawdown one until cleared by hand.
    """
    if today > state.trading_date:
        # The day starts from the last equity seen (close to the prior close),
        # so an overnight gap counts toward today's loss.
        state = replace(
            state,
            trading_date=today,
            day_baseline_equity_usd=state.last_equity_usd,
            opening_orders_today=0,
            is_daily_loss_halted=False,
        )
    peak_usd = max(state.peak_equity_usd, equity_usd)
    daily_loss_pct = _loss_pct(state.day_baseline_equity_usd, equity_usd)
    drawdown_pct = _loss_pct(peak_usd, equity_usd)
    return replace(
        state,
        peak_equity_usd=peak_usd,
        last_equity_usd=equity_usd,
        is_daily_loss_halted=state.is_daily_loss_halted
        or daily_loss_pct >= risk.daily_loss_halt_pct,
        is_drawdown_halted=state.is_drawdown_halted
        or drawdown_pct >= risk.max_drawdown_halt_pct,
    )


def apply_cash_flow(state: RiskState, amount_usd: Decimal) -> RiskState:
    """Shift baseline and peak by a deposit (positive) or withdrawal (negative).

    Old design 7.2.8: money moving in or out is neither profit nor loss.
    """
    return replace(
        state,
        day_baseline_equity_usd=state.day_baseline_equity_usd + amount_usd,
        peak_equity_usd=state.peak_equity_usd + amount_usd,
        last_equity_usd=state.last_equity_usd + amount_usd,
    )


def is_flow_seen(
    last_equity_usd: Decimal, equity_usd: Decimal, amount_usd: Decimal
) -> bool:
    """Whether the last observed equity already held a flow now being recorded.

    ``equity_usd`` holds the flow (the broker's cash has moved). The last
    observation either matches it or the equity before the flow; the nearer one
    says which.
    """
    before_flow = equity_usd - amount_usd
    return abs(equity_usd - last_equity_usd) < abs(before_flow - last_equity_usd)


def apply_seen_cash_flow(state: RiskState, amount_usd: Decimal) -> RiskState:
    """Record a flow the equity showed before the broker reported it.

    The observations since then counted it as a gain or loss. The day's
    baseline was set before it, so it moves; a peak above the last equity
    predates the flow and moves too, while a peak at the last equity was set
    after the flow and already holds it. Both halts stay as they are.
    """
    peak_usd = state.peak_equity_usd
    if peak_usd > state.last_equity_usd:
        peak_usd += amount_usd
    return replace(
        state,
        day_baseline_equity_usd=state.day_baseline_equity_usd + amount_usd,
        peak_equity_usd=peak_usd,
    )


def apply_flow_after_jump(
    state: RiskState,
    amount_usd: Decimal,
    *,
    jump_day: date,
    peak_before_usd: Decimal,
    max_after_usd: Decimal,
) -> RiskState:
    """Record a flow that arrived as an equity jump already observed.

    ``peak_before_usd`` is the peak just before the jump and ``max_after_usd``
    the highest equity since (it holds the flow), so the peak is what it would
    have been had the flow been recorded at the jump. The day's baseline moves
    only if the day has not rolled over since: a rollover takes the last equity,
    which already holds the flow. The halts stay as they are.
    """
    baseline_usd = state.day_baseline_equity_usd
    if state.trading_date == jump_day:
        baseline_usd += amount_usd
    return replace(
        state,
        day_baseline_equity_usd=baseline_usd,
        peak_equity_usd=max(peak_before_usd + amount_usd, max_after_usd),
    )


def rebase_equity(state: RiskState, equity_usd: Decimal) -> RiskState:
    """Restart baseline and peak when the equity's basis changes (ledger to
    whole account or back); the halts and today's opening count are kept."""
    return replace(
        state,
        day_baseline_equity_usd=equity_usd,
        peak_equity_usd=equity_usd,
        last_equity_usd=equity_usd,
    )


def record_opening_order(state: RiskState) -> RiskState:
    return replace(state, opening_orders_today=state.opening_orders_today + 1)


def clear_drawdown_halt(state: RiskState, equity_usd: Decimal) -> RiskState:
    """Lift the drawdown halt and restart the peak from current equity.

    Keeping the old peak would trip the halt again on the next update.
    """
    return replace(state, is_drawdown_halted=False, peak_equity_usd=equity_usd)


def _loss_pct(reference_usd: Decimal, equity_usd: Decimal) -> Decimal:
    if reference_usd <= 0:
        # An empty account has nothing to lose. Returning a full loss here would
        # latch the sticky drawdown halt forever; the cash floor check already
        # blocks buying with no money.
        return Decimal(0)
    return (reference_usd - equity_usd) / reference_usd
