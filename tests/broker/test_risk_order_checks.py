"""Order-level hard risk checks; pass, reject and boundary each."""

from collections.abc import Iterator, Mapping
from decimal import Decimal

import pytest

from core.domain import OrderSource, Quote, Rating, Side
from mcp_servers.broker.risk import (
    OrderIntent,
    RejectCode,
    Rejection,
    RiskDecision,
    evaluate_order,
    parse_order_intent,
)
from tests.broker.conftest import ContextFactory, make_intent, position


def codes(decision: RiskDecision) -> set[RejectCode]:
    return {rejection.code for rejection in decision.rejections}


def _raw(**overrides: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "decision_id": "decision-1",
        "symbol": "nvda",
        "side": "buy",
        "qty": "2",
        "limit_price_usd": "180.50",
        "rating": "buy",
        "source": "execution",
    }
    raw.update(overrides)
    return raw


# --- parsing -----------------------------------------------------------------


def test_parse_order_intent_accepts_valid_input() -> None:
    intent = parse_order_intent(_raw())
    assert intent == OrderIntent(
        decision_id="decision-1",
        symbol="NVDA",
        side=Side.BUY,
        qty=Decimal("2"),
        limit_price_usd=Decimal("180.50"),
        rating=Rating.BUY,
        source=OrderSource.EXECUTION,
    )


def test_parse_order_intent_defaults_source_to_execution() -> None:
    raw = _raw()
    del raw["source"]
    intent = parse_order_intent(raw)
    assert isinstance(intent, OrderIntent)
    assert intent.source is OrderSource.EXECUTION


@pytest.mark.parametrize(
    "bad_qty", ["NaN", "Infinity", "-5", "0", "abc", "1e-30", "0.00001", 1.5, 2, None]
)
def test_parse_order_intent_rejects_bad_qty(bad_qty: object) -> None:
    result = parse_order_intent(_raw(qty=bad_qty))
    assert isinstance(result, Rejection)
    assert result.code is RejectCode.INVALID_ORDER


@pytest.mark.parametrize("bad_price", ["NaN", "-1", "0", "sNaN", 180.5])
def test_parse_order_intent_rejects_bad_limit_price(bad_price: object) -> None:
    result = parse_order_intent(_raw(limit_price_usd=bad_price))
    assert isinstance(result, Rejection)
    assert result.code is RejectCode.INVALID_ORDER


@pytest.mark.parametrize(
    "override",
    [
        {"decision_id": ""},
        {"decision_id": "   "},
        {"side": "short"},
        {"rating": "strong buy"},
        {"source": "llm"},
        {"symbol": ""},
        {"symbol": "NV DA"},
    ],
)
def test_parse_order_intent_rejects_bad_fields(override: dict[str, object]) -> None:
    result = parse_order_intent(_raw(**override))
    assert isinstance(result, Rejection)
    assert result.code is RejectCode.INVALID_ORDER


def test_parse_order_intent_rejects_missing_field() -> None:
    raw = _raw()
    del raw["qty"]
    assert isinstance(parse_order_intent(raw), Rejection)


# --- 7.1.1 and 7.1.2: universe and what can be sold ---------------------------


def test_universe_passes_for_pool_stock(make_context: ContextFactory) -> None:
    assert evaluate_order(make_intent(), make_context()).is_approved


def test_universe_rejects_buy_outside_pool(make_context: ContextFactory) -> None:
    ctx = make_context(prices={"ZZZZ": "50"})
    decision = evaluate_order(make_intent(symbol="ZZZZ", limit="50"), ctx)
    assert codes(decision) == {RejectCode.NOT_IN_UNIVERSE}


def test_universe_boundary_inverse_whitelist_is_buyable(
    make_context: ContextFactory,
) -> None:
    # Holds a long position so the net-long rule allows a hedge.
    ctx = make_context(cash="9100", positions=(position("NVDA", "5", "170"),))
    decision = evaluate_order(make_intent(symbol="SH", limit="38"), ctx)
    assert decision.is_approved


def test_sell_of_held_symbol_outside_pool_passes(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9500", positions=(position("ZZZZ", "10", "40"),), prices={"ZZZZ": "50"}
    )
    intent = make_intent(symbol="ZZZZ", side=Side.SELL, qty="10", limit="50")
    assert evaluate_order(intent, ctx).is_approved


def test_sell_rejects_without_position(make_context: ContextFactory) -> None:
    intent = make_intent(side=Side.SELL)
    assert codes(evaluate_order(intent, make_context())) == {
        RejectCode.NO_POSITION_TO_SELL
    }


def test_sell_rejects_more_than_held(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9100", positions=(position("NVDA", "5", "170"),))
    intent = make_intent(side=Side.SELL, qty="6")
    assert codes(evaluate_order(intent, ctx)) == {RejectCode.SELL_EXCEEDS_POSITION}


def test_sell_boundary_exactly_held_qty_passes(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9100", positions=(position("NVDA", "5", "170"),))
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


# --- fractional shares --------------------------------------------------------


def test_fractional_rejects_when_not_allowed(make_context: ContextFactory) -> None:
    decision = evaluate_order(make_intent(qty="1.5"), make_context())
    assert codes(decision) == {RejectCode.FRACTIONAL_NOT_ALLOWED}


def test_fractional_passes_when_allowed(make_context: ContextFactory) -> None:
    ctx = make_context(allow_fractional_shares=True)
    assert evaluate_order(make_intent(qty="1.5"), ctx).is_approved


def test_fractional_boundary_integral_decimal_passes(
    make_context: ContextFactory,
) -> None:
    assert evaluate_order(make_intent(qty="2.0"), make_context()).is_approved


# --- 7.1.4: quote freshness ---------------------------------------------------


def test_quote_fresh_passes(make_context: ContextFactory) -> None:
    assert evaluate_order(make_intent(), make_context(quote_age_s=5)).is_approved


def test_quote_missing_rejects(make_context: ContextFactory) -> None:
    ctx = make_context(missing_quotes=("NVDA",))
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.QUOTE_MISSING}


def test_quote_stale_rejects(make_context: ContextFactory) -> None:
    ctx = make_context(quote_age_s=31)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.QUOTE_STALE}


def test_quote_boundary_exactly_thirty_seconds_passes(
    make_context: ContextFactory,
) -> None:
    assert evaluate_order(make_intent(), make_context(quote_age_s=30)).is_approved


def test_future_quote_rejected(make_context: ContextFactory) -> None:
    # A quote stamped well after now is a clock or feed fault.
    ctx = make_context(quote_age_s=-30)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.QUOTE_STALE}


def test_quote_a_moment_ahead_passes(make_context: ContextFactory) -> None:
    assert evaluate_order(make_intent(), make_context(quote_age_s=-2)).is_approved


def test_quote_stale_also_blocks_sells(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100", positions=(position("NVDA", "5", "170"),), quote_age_s=60
    )
    decision = evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx)
    assert codes(decision) == {RejectCode.QUOTE_STALE}


# --- 7.1.3: limit price deviation --------------------------------------------


def test_limit_deviation_passes_at_quote(make_context: ContextFactory) -> None:
    assert evaluate_order(make_intent(limit="180"), make_context()).is_approved


def test_limit_deviation_rejects_above(make_context: ContextFactory) -> None:
    decision = evaluate_order(make_intent(limit="181.81"), make_context())
    assert codes(decision) == {RejectCode.LIMIT_DEVIATION}


def test_limit_deviation_rejects_below(make_context: ContextFactory) -> None:
    decision = evaluate_order(make_intent(limit="178.19"), make_context())
    assert codes(decision) == {RejectCode.LIMIT_DEVIATION}


def test_limit_deviation_boundary_exactly_one_percent_passes(
    make_context: ContextFactory,
) -> None:
    assert evaluate_order(make_intent(limit="181.80"), make_context()).is_approved


# --- 7.1.5: position cap ------------------------------------------------------


def test_position_cap_passes_below(make_context: ContextFactory) -> None:
    ctx = make_context(prices={"NVDA": "200"})
    assert evaluate_order(make_intent(qty="9", limit="200"), ctx).is_approved


def test_position_cap_rejects_above(make_context: ContextFactory) -> None:
    ctx = make_context(prices={"NVDA": "200"})
    decision = evaluate_order(make_intent(qty="11", limit="200"), ctx)
    assert codes(decision) == {RejectCode.POSITION_CAP}


def test_position_cap_boundary_exactly_twenty_percent_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(prices={"NVDA": "200"})
    assert evaluate_order(make_intent(qty="10", limit="200"), ctx).is_approved


def test_position_cap_counts_existing_holding(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="8400", positions=(position("NVDA", "8", "190"),), prices={"NVDA": "200"}
    )
    decision = evaluate_order(make_intent(qty="3", limit="200"), ctx)
    assert codes(decision) == {RejectCode.POSITION_CAP}


def test_position_cap_uses_etf_limit(make_context: ContextFactory) -> None:
    ctx = make_context(prices={"SPY": "500"})
    passing = evaluate_order(make_intent(symbol="SPY", qty="5", limit="500"), ctx)
    assert passing.is_approved
    decision = evaluate_order(make_intent(symbol="SPY", qty="6", limit="500"), ctx)
    assert codes(decision) == {RejectCode.POSITION_CAP}


# --- 7.2.1: cash floor and reserve ------------------------------------------
# Account: 2800 cash plus SPY worth 7200, equity 10000. Floor 10%, reserve 10%.


def test_cash_floor_passes_with_room(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="2800", positions=(position("SPY", "10", "700"),), prices={"SPY": "720"}
    )
    intent = make_intent(qty="4", rating=Rating.OVERWEIGHT)
    assert evaluate_order(intent, ctx).is_approved


def test_cash_floor_rejects_overweight_using_reserve(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="2800", positions=(position("SPY", "10", "700"),), prices={"SPY": "720"}
    )
    intent = make_intent(qty="10", rating=Rating.OVERWEIGHT)
    assert codes(evaluate_order(intent, ctx)) == {RejectCode.CASH_FLOOR}


def test_cash_floor_boundary_buy_rating_may_use_reserve(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="2800", positions=(position("SPY", "10", "700"),), prices={"SPY": "720"}
    )
    assert evaluate_order(make_intent(qty="10"), ctx).is_approved


def test_cash_floor_rejects_buy_rating_below_hard_floor(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(
        cash="2800", positions=(position("SPY", "10", "700"),), prices={"SPY": "720"}
    )
    assert codes(evaluate_order(make_intent(qty="11"), ctx)) == {RejectCode.CASH_FLOOR}


# --- 7.1.7: earnings blackout -------------------------------------------------


def test_earnings_blackout_passes_three_trading_days_out(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(trading_days_to_earnings=3)
    assert evaluate_order(make_intent(), ctx).is_approved


def test_earnings_blackout_rejects_on_earnings_day(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(trading_days_to_earnings=0)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.EARNINGS_BLACKOUT}


def test_earnings_blackout_boundary_two_trading_days_rejects(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(trading_days_to_earnings=2)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.EARNINGS_BLACKOUT}


def test_earnings_blackout_does_not_block_sells(make_context: ContextFactory) -> None:
    ctx = make_context(
        cash="9100",
        positions=(position("NVDA", "5", "170"),),
        trading_days_to_earnings=0,
    )
    assert evaluate_order(make_intent(side=Side.SELL, qty="5"), ctx).is_approved


# --- 7.1.8: no adding to a losing position ------------------------------------


def test_add_to_winning_position_passes(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9150", positions=(position("NVDA", "5", "170"),))
    assert evaluate_order(make_intent(), ctx).is_approved


def test_add_to_losing_position_rejects(make_context: ContextFactory) -> None:
    ctx = make_context(cash="9000", positions=(position("NVDA", "5", "200"),))
    assert codes(evaluate_order(make_intent(), ctx)) == {
        RejectCode.ADD_TO_LOSING_POSITION
    }


def test_add_to_losing_position_boundary_at_cost_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(cash="9100", positions=(position("NVDA", "5", "180"),))
    assert evaluate_order(make_intent(), ctx).is_approved


# --- 7.1.9: stop-out cooldown -------------------------------------------------


def test_cooldown_rejects_one_day_after_stop(make_context: ContextFactory) -> None:
    ctx = make_context(trading_days_since_stop_out=1)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.COOLDOWN}


def test_cooldown_rejects_same_day_as_stop(make_context: ContextFactory) -> None:
    ctx = make_context(trading_days_since_stop_out=0)
    assert codes(evaluate_order(make_intent(), ctx)) == {RejectCode.COOLDOWN}


def test_cooldown_boundary_two_days_after_stop_passes(
    make_context: ContextFactory,
) -> None:
    ctx = make_context(trading_days_since_stop_out=2)
    assert evaluate_order(make_intent(), ctx).is_approved


# --- aggregation and failure handling ----------------------------------------


def test_evaluate_returns_all_failed_reasons(make_context: ContextFactory) -> None:
    ctx = make_context(prices={"NVDA": "200"})
    decision = evaluate_order(make_intent(qty="11", limit="210"), ctx)
    assert codes(decision) == {RejectCode.POSITION_CAP, RejectCode.LIMIT_DEVIATION}


class _ExplodingQuotes(Mapping[str, Quote]):
    def __getitem__(self, key: str) -> Quote:
        raise RuntimeError("quote store unavailable")

    def __iter__(self) -> Iterator[str]:
        raise RuntimeError("quote store unavailable")

    def __len__(self) -> int:
        raise RuntimeError("quote store unavailable")


def test_evaluate_converts_internal_exception_to_rejection(
    make_context: ContextFactory,
) -> None:
    from dataclasses import replace

    ctx = replace(make_context(), quotes=_ExplodingQuotes())
    decision = evaluate_order(make_intent(), ctx)
    assert not decision.is_approved
    assert codes(decision) == {RejectCode.INTERNAL_ERROR}
