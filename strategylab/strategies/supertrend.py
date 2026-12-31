from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.indicators import atr
from strategylab.models import Style

PERIOD = 10
MULTIPLIER = 3.0


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    """The script's bands: each one only ratchets while the previous close
    stays on its side, and the trend flips on a close past the previous band."""
    close, mid, width = arrays(
        col(frame, "close"),
        (col(frame, "high") + col(frame, "low")) / 2,
        atr(frame, PERIOD),
    )
    size = len(frame)
    ready = ~np.isnan(width)
    up_band = np.full(size, np.nan)
    down_band = np.full(size, np.nan)
    hold = np.zeros(size, dtype=bool)
    level = np.full(size, np.nan)
    trend_up = True  # the script starts its trend at 1
    for i in range(size):
        if not ready[i]:
            continue
        up_band[i] = mid[i] - MULTIPLIER * width[i]
        down_band[i] = mid[i] + MULTIPLIER * width[i]
        if i > 0 and ready[i - 1]:
            up_prev, down_prev = up_band[i - 1], down_band[i - 1]
            if close[i - 1] > up_prev:
                up_band[i] = max(up_band[i], up_prev)
            if close[i - 1] < down_prev:
                down_band[i] = min(down_band[i], down_prev)
            if not trend_up and close[i] > down_prev:
                trend_up = True
            elif trend_up and close[i] < up_prev:
                trend_up = False
        hold[i] = trend_up
        level[i] = up_band[i] if trend_up else down_band[i]
    return result(frame, ready, hold, level)


def explain(row: Row, hold: bool) -> str:
    if hold:
        return (
            f"trend up; a close below the SuperTrend line {price(row['level'])} exits"
        )
    return f"trend down; a close above the SuperTrend line {price(row['level'])} buys"


STRATEGY = Strategy(
    id="supertrend",
    name="SuperTrend 10/3",
    style=Style.TREND,
    params={"atr_period": PERIOD, "multiplier": MULTIPLIER},
    live_since=date(2026, 12, 22),
    summary="ATR 10 (Wilder) times 3 around the high-low midpoint; hold while "
    "the trend is up.",
    source=Source(
        title="SuperTrend",
        author="KivancOzbilgic",
        url="https://www.tradingview.com/script/r6dAP7yi/",
    ),
    differs="Long only: flat while the trend is down instead of short.",
    compute=compute,
    explain=explain,
)
