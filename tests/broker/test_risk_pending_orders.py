"""Open orders count toward account limits as if they had filled.

Without this, several resting buys each pass alone and together breach the
position cap or cash floor once they fill (final review C1).
"""

from core.domain import Side
from mcp_servers.broker.risk import RejectCode, RiskDecision, evaluate_order
from tests.broker.conftest import ContextFactory, make_intent, pending, position


def codes(decision: RiskDecision) -> set[RejectCode]:
    return {rejection.code for rejection in decision.rejections}


def test_pending_buy_counts_toward_position_cap(make_context: ContextFactory) -> None:
    # 1440 USD already resting + 720 new = 2160 > 2000 cap.
    ctx = make_context(pending_orders=(pending("NVDA", Side.BUY, "8", "180"),))
    decision = evaluate_order(make_intent(qty="4"), ctx)
    assert codes(decision) == {RejectCode.POSITION_CAP}


def test_pending_buy_on_other_symbol_does_not_touch_cap(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(pending_orders=(pending("AAPL", Side.BUY, "8", "230"),))
    assert evaluate_order(make_intent(qty="4"), ctx).is_approved


def test_pending_buys_reserve_cash(make_context: ContextFactory) -> None:
    # Four resting buys hold 7560 USD of the 10000 cash; 2440 - 1800 < 1000 floor.
    resting = (
        pending("AAPL", Side.BUY, "8", "230"),
        pending("MSFT", Side.BUY, "4", "480"),
        pending("SPY", Side.BUY, "2", "680"),
        pending("QQQ", Side.BUY, "4", "610"),
    )
    ctx = make_context(pending_orders=resting)
    decision = evaluate_order(make_intent(qty="10"), ctx)
    assert codes(decision) == {RejectCode.CASH_FLOOR}


def test_pending_sell_reduces_sellable_qty(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        pending_orders=(pending("NVDA", Side.SELL, "5", "181"),),
    )
    decision = evaluate_order(make_intent(side=Side.SELL, qty="5", limit="181"), ctx)
    assert codes(decision) == {RejectCode.SELL_EXCEEDS_POSITION}


def test_pending_sell_leaves_rest_sellable(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        pending_orders=(pending("NVDA", Side.SELL, "3", "181"),),
    )
    intent = make_intent(side=Side.SELL, qty="2", limit="181")
    assert evaluate_order(intent, ctx).is_approved


def test_pending_buy_of_new_symbol_counts_toward_max_positions(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="8000",
        positions=(
            position("AAPL", "1", "200"),
            position("MSFT", "1", "400"),
            position("SPY", "1", "600"),
            position("QQQ", "1", "600"),
        ),
        pending_orders=(pending("PSQ", Side.BUY, "1", "33"),),
    )
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.MAX_POSITIONS}


def test_pending_inverse_buy_counts_toward_inverse_cap(
    make_context: ContextFactory,
) -> None:
    # Long AAPL 920, SH 400 held, PSQ 400 resting: another 40 USD breaches 8%.
    ctx = make_context(
        cash="8680",
        positions=(position("AAPL", "4", "200"), position("SH", "10", "40")),
        prices={"SH": "40", "PSQ": "40"},
        pending_orders=(pending("PSQ", Side.BUY, "10", "40"),),
    )
    decision = evaluate_order(make_intent(symbol="SH", qty="1", limit="40"), ctx)
    assert codes(decision) == {RejectCode.INVERSE_TOTAL_CAP}


def test_pending_long_buy_counts_toward_net_long(make_context: ContextFactory) -> None:
    # No longs held, but 460 USD of AAPL resting covers a 440 USD hedge.
    ctx = make_context(
        prices={"SH": "40"},
        pending_orders=(pending("AAPL", Side.BUY, "2", "230"),),
    )
    intent = make_intent(symbol="SH", qty="11", limit="40")
    assert evaluate_order(intent, ctx).is_approved


def test_pending_orders_value_at_limit_price(make_context: ContextFactory) -> None:
    # A resting buy at 200 is valued at its limit, not the 180 quote: 2000 + 0 ok,
    # one more share breaches.
    ctx = make_context(pending_orders=(pending("NVDA", Side.BUY, "10", "200"),))
    assert codes(evaluate_order(make_intent(qty="1"), ctx)) == {RejectCode.POSITION_CAP}
