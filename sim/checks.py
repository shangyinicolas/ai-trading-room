"""Invariant checks for the simulation that can actually fail.

The account the broker reports is cash plus holdings at the latest quote, so
comparing it with the close only proves the quote was set. These checks go
back to the fills instead: cash and every holding must follow from the
initial cash and the recorded fills.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

_TOLERANCE = Decimal("0.01")
_OPEN = {"submitting", "submitted", "uncertain"}


@dataclass(frozen=True)
class LedgerFill:
    side: str
    symbol: str
    qty: Decimal
    price_usd: Decimal


def ledger_violations(
    initial_cash_usd: Decimal,
    fills: Iterable[LedgerFill],
    cash_usd: Decimal,
    positions: Mapping[str, Decimal],
) -> list[str]:
    """Cash and holdings rebuilt from the fills must match the account."""
    cash = initial_cash_usd
    held: dict[str, Decimal] = {}
    for fill in fills:
        sign = 1 if fill.side == "buy" else -1
        cash -= sign * fill.qty * fill.price_usd
        held[fill.symbol] = held.get(fill.symbol, Decimal(0)) + sign * fill.qty
    problems: list[str] = []
    if abs(cash - cash_usd) > _TOLERANCE:
        problems.append(f"cash {cash_usd} but the fills give {cash}")
    for symbol in sorted({*held, *positions}):
        expected = held.get(symbol, Decimal(0))
        actual = positions.get(symbol, Decimal(0))
        if expected != actual:
            problems.append(f"{symbol}: holding {actual} but the fills give {expected}")
    return problems


def duplicate_decisions(orders: Iterable[tuple[str, str]]) -> list[str]:
    """Decision ids sent more than once (rejected attempts do not count)."""
    counts = Counter(decision for decision, status in orders if status != "rejected")
    return sorted(decision for decision, count in counts.items() if count > 1)


def still_open(status: str) -> bool:
    return status in _OPEN
