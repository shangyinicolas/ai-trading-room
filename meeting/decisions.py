"""Structured trading decisions and user modifications (pure functions).

Numbers from the LLM arrive as decimal strings and are checked here, never
parsed out of free text.
"""

from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from core.domain import Rating

# How bullish each rating is; the portfolio manager may only move down this scale.
_BULLISHNESS = {
    Rating.BUY: 4,
    Rating.OVERWEIGHT: 3,
    Rating.HOLD: 2,
    Rating.REVIEW: 2,
    Rating.UNDERWEIGHT: 1,
    Rating.SELL: 0,
}


def parse_weight(text: str | None) -> Decimal:
    """A fraction of equity between 0 and 1, from a decimal string."""
    try:
        value = Decimal(text or "")
    except InvalidOperation as error:
        raise ValueError(f"target weight {text!r} is not a number") from error
    if not value.is_finite() or value < 0 or value > 1:
        raise ValueError(f"target weight {text!r} must be between 0 and 1")
    return value


class TradeDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    rating: Rating
    target_weight_pct: str
    """Fraction of equity as a decimal string, e.g. "0.12" for 12%."""
    rationale: str
    confidence: str

    def target_weight(self) -> Decimal:
        return parse_weight(self.target_weight_pct)


def hold_decision(symbol: str, reason: str) -> TradeDecision:
    """The decision used whenever a decision cannot be made."""
    return TradeDecision(
        symbol=symbol,
        rating=Rating.HOLD,
        target_weight_pct="0",
        rationale=reason,
        confidence="0",
    )


def clamp_to_trader(
    trader: TradeDecision, pm: TradeDecision
) -> tuple[TradeDecision, bool]:
    """Keep the portfolio manager's decision no more aggressive than the trader's.

    Returns the final decision and whether anything had to be clamped.
    """
    clamped = False
    rating = pm.rating
    if _BULLISHNESS[pm.rating] > _BULLISHNESS[trader.rating]:
        rating, clamped = trader.rating, True
    weight = pm.target_weight_pct
    try:
        if pm.target_weight() > trader.target_weight():
            weight, clamped = trader.target_weight_pct, True
    except ValueError:
        weight, clamped = trader.target_weight_pct, True
    if not clamped:
        return pm, False
    return pm.model_copy(update={"rating": rating, "target_weight_pct": weight}), True


def adds_risk(before: TradeDecision, after: TradeDecision | None) -> bool:
    """Whether a change makes the decision more aggressive: a rating
    further toward Buy, or a larger target weight. Cancelling never does."""
    if after is None:
        return False
    if _BULLISHNESS[after.rating] > _BULLISHNESS[before.rating]:
        return True
    try:
        return after.target_weight() > before.target_weight()
    except ValueError:
        return True  # an unreadable weight is a doubt, so it is confirmed


class ModificationField(StrEnum):
    RATING = "rating"
    TARGET_WEIGHT = "target_weight"
    CANCEL = "cancel"


class Modification(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    field: ModificationField
    value: str | None = None


class ManagerRouting(BaseModel):
    """How the Manager handles a user message that names no role."""

    action: Literal["note", "modify", "ask", "clarify"]
    target_role: str | None = None
    modification: Modification | None = None
    question: str | None = None


def apply_modification(
    decision: TradeDecision, mod: Modification
) -> TradeDecision | None:
    """Apply a user's change; None means do not trade this symbol."""
    if mod.symbol != decision.symbol:
        raise ValueError(f"modification symbol {mod.symbol} is not {decision.symbol}")
    match mod.field:
        case ModificationField.CANCEL:
            return None
        case ModificationField.RATING:
            try:
                rating = Rating((mod.value or "").lower())
            except ValueError as error:
                raise ValueError(f"unknown rating {mod.value!r}") from error
            update: dict[str, object] = {"rating": rating}
            if rating in (Rating.BUY, Rating.OVERWEIGHT) and (
                parse_weight(decision.target_weight_pct) == 0
            ):
                # A raise from a zero-weight Hold: without this the order would
                # target 0 and sell the position. "1" leaves the rating's own
                # ceiling as the only limit.
                update["target_weight_pct"] = "1"
            return decision.model_copy(update=update)
        case ModificationField.TARGET_WEIGHT:
            weight = parse_weight(mod.value)
            return decision.model_copy(update={"target_weight_pct": str(weight)})
