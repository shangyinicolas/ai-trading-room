"""Every library strategy's position on one symbol after the latest close.

The data server's tool and the shadow ledger both run ``Strategy.compute`` on
the same bars, so a role sees the signal the ledger records.
"""

import logging
import math
from collections.abc import Sequence
from decimal import Decimal

import pandas as pd

from strategylab.base import Strategy, col
from strategylab.models import Change, Position, StrategySignal

logger = logging.getLogger(__name__)

_CENT = Decimal("0.01")
NOTE = (
    "Every strategy in the library, computed on daily closes: hold means hold from "
    "the next open. Signals are recorded in a shadow ledger, never traded. Report "
    "all of them, not just the ones that agree with you."
)


def _days_in_position(hold: pd.Series, ready: pd.Series) -> int:
    last = bool(hold.iloc[-1])
    days = 0
    for held, usable in zip(hold.iloc[::-1], ready.iloc[::-1], strict=True):
        if not usable or bool(held) != last:
            break
        days += 1
    return days


def signal_for(strategy: Strategy, frame: pd.DataFrame) -> StrategySignal:
    source = f"{strategy.source.title} by {strategy.source.author}"
    computed = strategy.compute(frame) if len(frame) else None
    if computed is None or not bool(computed["ready"].iloc[-1]):
        return StrategySignal(
            id=strategy.id,
            name=strategy.name,
            style=strategy.style,
            source=source,
            position=Position.NOT_READY,
            change=None,
            days_in_position=0,
            level_usd=None,
            reason=f"not enough history ({len(frame)} bars)",
        )
    row = computed.iloc[-1]
    hold = bool(row["hold"])
    change = None
    if len(computed) > 1 and bool(computed["ready"].iloc[-2]):
        before = bool(computed["hold"].iloc[-2])
        if hold != before:
            change = Change.ENTERED if hold else Change.EXITED
    level = float(row["level"])
    return StrategySignal(
        id=strategy.id,
        name=strategy.name,
        style=strategy.style,
        source=source,
        position=Position.HOLD if hold else Position.FLAT,
        change=change,
        days_in_position=_days_in_position(
            col(computed, "hold"), col(computed, "ready")
        ),
        level_usd=None if math.isnan(level) else Decimal(str(level)).quantize(_CENT),
        reason=strategy.explain({str(k): float(v) for k, v in row.items()}, hold),
    )


def signals(
    strategies: Sequence[Strategy], frame: pd.DataFrame
) -> list[StrategySignal]:
    return [signal_for(s, frame) for s in strategies]
