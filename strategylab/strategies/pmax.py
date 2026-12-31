from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.indicators import atr, ema
from strategylab.models import Style

MA_LENGTH = 10
ATR_PERIOD = 10
MULTIPLIER = 3.0


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    """SuperTrend's trailing stops built around an EMA instead of the price;
    the direction flips when the EMA crosses the previous opposite stop."""
    average = ema((col(frame, "high") + col(frame, "low")) / 2, MA_LENGTH)
    avg, width = arrays(average, atr(frame, ATR_PERIOD))
    size = len(frame)
    ready = ~np.isnan(avg) & ~np.isnan(width)
    long_stop = np.full(size, np.nan)
    short_stop = np.full(size, np.nan)
    hold = np.zeros(size, dtype=bool)
    level = np.full(size, np.nan)
    rising = True
    for i in range(size):
        if not ready[i]:
            continue
        long_stop[i] = avg[i] - MULTIPLIER * width[i]
        short_stop[i] = avg[i] + MULTIPLIER * width[i]
        if i > 0 and ready[i - 1]:
            long_prev, short_prev = long_stop[i - 1], short_stop[i - 1]
            if avg[i] > long_prev:
                long_stop[i] = max(long_stop[i], long_prev)
            if avg[i] < short_prev:
                short_stop[i] = min(short_stop[i], short_prev)
            if not rising and avg[i] > short_prev:
                rising = True
            elif rising and avg[i] < long_prev:
                rising = False
        hold[i] = rising
        level[i] = long_stop[i] if rising else short_stop[i]
    return result(frame, ready, hold, level, ema=average)


def explain(row: Row, hold: bool) -> str:
    text = f"EMA {price(row['ema'])}, PMax {price(row['level'])}"
    if hold:
        return f"{text}; exits when the EMA crosses under PMax"
    return f"{text}; buys when the EMA crosses above PMax"


STRATEGY = Strategy(
    id="pmax",
    name="PMax 10/10/3",
    style=Style.TREND,
    params={"ma_length": MA_LENGTH, "atr_period": ATR_PERIOD, "multiplier": MULTIPLIER},
    live_since=date(2026, 12, 22),
    summary="A SuperTrend-style trailing line 3 ATR(10) around a 10-day EMA of the "
    "high-low midpoint; hold while the EMA is above it.",
    source=Source(
        title="Profit Maximizer PMax (strategy version: PMax Explorer)",
        author="KivancOzbilgic",
        url="https://www.tradingview.com/script/sU9molfV/",
    ),
    differs="The page did not state numeric defaults; EMA 10, ATR 10 and 3 are the "
    "commonly used ones. Long only, flat when the EMA is under PMax. Strategy "
    "version: https://www.tradingview.com/script/nHGK4Qtp/",
    compute=compute,
    explain=explain,
)
