from decimal import Decimal

import pytest

from core.domain import Rating
from meeting.decisions import (
    Modification,
    ModificationField,
    TradeDecision,
    apply_modification,
    clamp_to_trader,
    hold_decision,
)


def decision(rating: Rating = Rating.BUY, weight: str = "0.20") -> TradeDecision:
    return TradeDecision(
        symbol="NVDA",
        rating=rating,
        target_weight_pct=weight,
        rationale="because",
        confidence="0.6",
    )


def test_target_weight_parses_decimal_string() -> None:
    assert decision(weight="0.12").target_weight() == Decimal("0.12")


@pytest.mark.parametrize("bad", ["NaN", "-0.1", "1.5", "abc", "", "Infinity"])
def test_target_weight_rejects_garbage(bad: str) -> None:
    with pytest.raises(ValueError, match="target weight"):
        decision(weight=bad).target_weight()


def test_hold_decision_has_hold_rating() -> None:
    held = hold_decision("SPY", "trader unavailable")
    assert held.rating is Rating.HOLD
    assert held.symbol == "SPY"
    assert "unavailable" in held.rationale


def test_pm_more_conservative_passes_unchanged() -> None:
    pm = decision(Rating.OVERWEIGHT, "0.10")
    assert clamp_to_trader(decision(), pm) == (pm, False)


def test_pm_more_aggressive_rating_is_clamped() -> None:
    final, clamped = clamp_to_trader(
        decision(Rating.HOLD, "0.10"), decision(Rating.BUY, "0.10")
    )
    assert clamped
    assert final.rating is Rating.HOLD


def test_pm_higher_weight_is_clamped() -> None:
    final, clamped = clamp_to_trader(
        decision(Rating.BUY, "0.10"), decision(Rating.BUY, "0.20")
    )
    assert clamped
    assert final.target_weight() == Decimal("0.10")


def test_pm_invalid_weight_falls_back_to_trader_weight() -> None:
    final, clamped = clamp_to_trader(
        decision(Rating.BUY, "0.10"), decision(Rating.BUY, "NaN")
    )
    assert clamped
    assert final.target_weight() == Decimal("0.10")


def test_review_ranks_like_hold() -> None:
    pm = decision(Rating.REVIEW, "0.10")
    assert clamp_to_trader(decision(Rating.HOLD, "0.10"), pm) == (pm, False)


def test_apply_rating_modification() -> None:
    mod = Modification(symbol="NVDA", field=ModificationField.RATING, value="hold")
    modified = apply_modification(decision(), mod)
    assert modified is not None
    assert modified.rating is Rating.HOLD


def test_apply_weight_modification() -> None:
    mod = Modification(
        symbol="NVDA", field=ModificationField.TARGET_WEIGHT, value="0.02"
    )
    modified = apply_modification(decision(), mod)
    assert modified is not None
    assert modified.target_weight() == Decimal("0.02")


@pytest.mark.parametrize("bad", ["two percent", "NaN", "2", None])
def test_apply_weight_modification_rejects_non_number(bad: str | None) -> None:
    mod = Modification(symbol="NVDA", field=ModificationField.TARGET_WEIGHT, value=bad)
    with pytest.raises(ValueError, match="target weight"):
        apply_modification(decision(), mod)


def test_apply_rating_modification_rejects_unknown_rating() -> None:
    mod = Modification(symbol="NVDA", field=ModificationField.RATING, value="moon")
    with pytest.raises(ValueError, match="rating"):
        apply_modification(decision(), mod)


def test_cancel_modification_returns_none() -> None:
    mod = Modification(symbol="NVDA", field=ModificationField.CANCEL, value=None)
    assert apply_modification(decision(), mod) is None


def test_modification_for_other_symbol_rejected() -> None:
    mod = Modification(symbol="SPY", field=ModificationField.CANCEL, value=None)
    with pytest.raises(ValueError, match="symbol"):
        apply_modification(decision(), mod)
