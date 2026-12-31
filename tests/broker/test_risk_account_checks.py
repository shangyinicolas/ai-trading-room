"""Account-level checks, breakers and emergency stop."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from core.domain import OrderSource, Side
from mcp_servers.broker.risk import RejectCode, RiskDecision, evaluate_order
from mcp_servers.broker.state import RiskState, initial_state
from tests.broker.conftest import ContextFactory, make_intent, position

DAY = date(2026, 11, 18)


def codes(decision: RiskDecision) -> set[RejectCode]:
    return {rejection.code for rejection in decision.rejections}


def _state(**overrides: object) -> RiskState:
    return replace(initial_state(DAY, Decimal("10000")), **overrides)  # type: ignore[arg-type]


# --- 7.2.2: at most five positions ----------------------------------------------

FIVE_POSITIONS = (
    position("AAPL", "1", "200"),
    position("MSFT", "1", "400"),
    position("SPY", "1", "600"),
    position("QQQ", "1", "600"),
    position("PSQ", "1", "30"),
)


def test_max_positions_rejects_sixth_symbol(make_context: ContextFactory) -> None:
    ctx = make_context(cash="8000", positions=FIVE_POSITIONS)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.MAX_POSITIONS}


def test_max_positions_passes_adding_to_held_symbol(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(cash="8000", positions=FIVE_POSITIONS)
    intent = make_intent(symbol="AAPL", limit="230")
    assert evaluate_order(intent, ctx).is_approved


def test_max_positions_boundary_fifth_symbol_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(cash="8000", positions=FIVE_POSITIONS[:4])
    assert evaluate_order(make_intent(), ctx).is_approved


# --- 7.2.3: inverse ETFs at most 8% combined ------------------------------------
# Long AAPL 920 USD, SH 400 USD, cash 8680: equity 10000.

INVERSE_PRICES = {"SH": "40", "PSQ": "40"}
INVERSE_POSITIONS = (position("AAPL", "4", "200"), position("SH", "10", "40"))


def test_inverse_total_passes_below_cap(make_context: ContextFactory) -> None:
    ctx = make_context(cash="8680", positions=INVERSE_POSITIONS, prices=INVERSE_PRICES)
    intent = make_intent(symbol="PSQ", qty="5", limit="40")
    assert evaluate_order(intent, ctx).is_approved


def test_inverse_total_rejects_above_cap(make_context: ContextFactory) -> None:
    ctx = make_context(cash="8680", positions=INVERSE_POSITIONS, prices=INVERSE_PRICES)
    intent = make_intent(symbol="PSQ", qty="11", limit="40")
    assert codes(evaluate_order(intent, ctx)) == {RejectCode.INVERSE_TOTAL_CAP}


def test_inverse_total_boundary_exactly_eight_percent_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(cash="8680", positions=INVERSE_POSITIONS, prices=INVERSE_PRICES)
    intent = make_intent(symbol="PSQ", qty="10", limit="40")
    assert evaluate_order(intent, ctx).is_approved


# --- 7.2.4: net long ----------------------------------------------------------
# Long AAPL 460 USD, cash 9540: equity 10000.

NET_LONG_POSITIONS = (position("AAPL", "2", "200"),)


def test_net_long_passes_when_hedge_is_smaller(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9540", positions=NET_LONG_POSITIONS, prices={"SH": "40"})
    intent = make_intent(symbol="SH", qty="11", limit="40")
    assert evaluate_order(intent, ctx).is_approved


def test_net_long_rejects_net_short(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9540", positions=NET_LONG_POSITIONS, prices={"SH": "40"})
    intent = make_intent(symbol="SH", qty="12", limit="40")
    assert codes(evaluate_order(intent, ctx)) == {RejectCode.NET_SHORT}


def test_net_long_boundary_exactly_flat_passes(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9540", positions=NET_LONG_POSITIONS, prices={"SH": "46"})
    intent = make_intent(symbol="SH", qty="10", limit="46")
    assert evaluate_order(intent, ctx).is_approved


def test_net_long_rejects_inverse_with_no_longs(make_context: ContextFactory) -> None:
    intent = make_intent(symbol="SH", limit="38")
    assert codes(evaluate_order(intent, make_context())) == {RejectCode.NET_SHORT}


def test_net_long_counts_symbols_outside_pool_as_stock(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="9500", positions=(position("ZZZZ", "10", "40"),), prices={"ZZZZ": "50"}
    )
    intent = make_intent(symbol="SH", qty="10", limit="38")
    assert evaluate_order(intent, ctx).is_approved


# --- 7.2.5: at most five opening orders a day -------------------------------------


def test_opening_orders_pass_below_limit(make_context: ContextFactory) -> None:
    ctx = make_context(state=_state(opening_orders_today=3))
    assert evaluate_order(make_intent(), ctx).is_approved


def test_opening_orders_reject_at_limit(make_context: ContextFactory) -> None:
    ctx = make_context(state=_state(opening_orders_today=5))
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.MAX_OPENING_ORDERS}


def test_opening_orders_boundary_fifth_order_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(state=_state(opening_orders_today=4))
    assert evaluate_order(make_intent(), ctx).is_approved


def test_opening_order_limit_does_not_block_sells(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        state=_state(opening_orders_today=5),
    )
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


# --- 7.2.6 and 7.2.7: circuit breakers -------------------------------------------


def test_daily_loss_halt_rejects_buy(make_context: ContextFactory) -> None:
    ctx = make_context(state=_state(is_daily_loss_halted=True))
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.DAILY_LOSS_HALT}


def test_daily_loss_halt_absent_passes(make_context: ContextFactory) -> None:
    ctx = make_context(state=_state(is_daily_loss_halted=False))
    assert evaluate_order(make_intent(), ctx).is_approved


def test_sell_allowed_during_daily_loss_halt(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        state=_state(is_daily_loss_halted=True),
    )
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


def test_drawdown_halt_rejects_buy(make_context: ContextFactory) -> None:
    ctx = make_context(state=_state(is_drawdown_halted=True))
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.DRAWDOWN_HALT}


def test_sell_allowed_during_drawdown_halt(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        state=_state(is_drawdown_halted=True),
    )
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


# --- 7.3: STOP file -------------------------------------------------------------


def test_stop_file_rejects_buy(make_context: ContextFactory) -> None:
    ctx = make_context(is_stop_file_present=True)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.STOP_FILE}


def test_stop_file_absent_passes(make_context: ContextFactory) -> None:
    assert evaluate_order(make_intent(), make_context()).is_approved


def test_sell_allowed_with_stop_file_present(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        is_stop_file_present=True,
    )
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


# --- guard may only reduce ------------------------


def test_guard_buy_forbidden(make_context: ContextFactory) -> None:
    intent = make_intent(source=OrderSource.GUARD)
    assert codes(evaluate_order(intent, make_context())) == {
        RejectCode.GUARD_BUY_FORBIDDEN
    }


def test_guard_sell_allowed(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9100", positions=(position("NVDA", "5", "170"),))
    intent = make_intent(side=Side.SELL, qty="5", source=OrderSource.GUARD)
    assert evaluate_order(intent, ctx).is_approved
