"""Domain types shared by sizing, risk and the broker gateway."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


class Rating(StrEnum):
    BUY = "buy"
    OVERWEIGHT = "overweight"
    HOLD = "hold"
    UNDERWEIGHT = "underweight"
    SELL = "sell"
    REVIEW = "review"


class AssetClass(StrEnum):
    STOCK = "stock"
    ETF = "etf"
    INVERSE_ETF = "inverse_etf"


class OrderSource(StrEnum):
    EXECUTION = "execution"
    GUARD = "guard"


class OrderStatus(StrEnum):
    SUBMITTING = "submitting"
    SUBMITTED = "submitted"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    UNCERTAIN = "uncertain"

    @property
    def is_active(self) -> bool:
        """True when the order may hold or have used broker capacity."""
        return self in _ACTIVE_STATUSES


_ACTIVE_STATUSES = frozenset(
    {
        OrderStatus.SUBMITTING,
        OrderStatus.SUBMITTED,
        OrderStatus.FILLED,
        OrderStatus.UNCERTAIN,
    }
)


@dataclass(frozen=True)
class Quote:
    symbol: str
    price_usd: Decimal
    as_of: datetime


@dataclass(frozen=True)
class Position:
    symbol: str
    qty: Decimal
    avg_cost_usd: Decimal


@dataclass(frozen=True)
class AccountSnapshot:
    cash_usd: Decimal
    positions: tuple[Position, ...]

    def position(self, symbol: str) -> Position | None:
        """Return the position in ``symbol`` or None when not held."""
        for position in self.positions:
            if position.symbol == symbol:
                return position
        return None


@dataclass(frozen=True)
class Fill:
    fill_id: str
    order_id: str
    qty: Decimal
    price_usd: Decimal
    filled_at: datetime
