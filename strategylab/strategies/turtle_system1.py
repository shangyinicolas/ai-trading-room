from datetime import date
from typing import cast

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.models import Style

ENTRY = 20
EXIT = 10


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    high_through = cast(pd.Series, col(frame, "high").rolling(ENTRY).max())
    low_through = cast(pd.Series, col(frame, "low").rolling(EXIT).min())
    close, breakout, breakdown = arrays(
        col(frame, "close"), high_through.shift(1), low_through.shift(1)
    )
    ready = ~np.isnan(breakout) & ~np.isnan(breakdown)
    hold = np.zeros(len(frame), dtype=bool)
    holding = False
    for i in range(len(frame)):
        if not ready[i]:
            continue
        if not holding and close[i] > breakout[i]:
            holding = True
        elif holding and close[i] < breakdown[i]:
            holding = False
        hold[i] = holding
    # The line tomorrow's close is measured against includes today's bar.
    level = np.where(hold, low_through.to_numpy(), high_through.to_numpy())
    return result(frame, ready, hold, level)


def explain(row: Row, hold: bool) -> str:
    if hold:
        return (
            f"in a breakout; a close below the 10-day low {price(row['level'])} exits"
        )
    return f"no breakout; a close above the 20-day high {price(row['level'])} buys"


STRATEGY = Strategy(
    id="turtle_system1",
    name="Turtle System 1",
    style=Style.BREAKOUT,
    params={"entry_days": ENTRY, "exit_days": EXIT},
    live_since=date(2026, 12, 22),
    summary="Buy on a close above the prior 20-session high; sell on a close below "
    "the prior 10-session low.",
    source=Source(
        title="Turtle System 1",
        author="KobeChan1",
        url="https://www.tradingview.com/script/tmoU0ZxW-Turtle-System-1",
    ),
    differs="Long only and equal weight: no 2N ATR stop, no unit sizing and no "
    "skip after a winning breakout.",
    compute=compute,
    explain=explain,
)
