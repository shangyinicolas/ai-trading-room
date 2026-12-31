from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, result
from strategylab.indicators import crossed_above, crossed_below, ema
from strategylab.models import Style

FAST = 12
SLOW = 26
SIGNAL = 9


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    close = col(frame, "close")
    line = ema(close, FAST) - ema(close, SLOW)
    signal = ema(line, SIGNAL)
    histogram = line - signal
    (hist,) = arrays(histogram)
    zero = np.zeros(len(frame))
    ready = ~np.isnan(hist)
    hold = np.zeros(len(frame), dtype=bool)
    holding = False
    for i in range(len(frame)):
        if not ready[i]:
            continue
        if crossed_above(hist, zero, i):
            holding = True
        elif crossed_below(hist, zero, i):
            holding = False
        hold[i] = holding
    return result(frame, ready, hold, np.nan, macd=line, histogram=histogram)


def explain(row: Row, hold: bool) -> str:
    text = f"MACD {row['macd']:+.2f}, histogram {row['histogram']:+.2f}"
    if hold:
        return f"{text}; exits when the histogram crosses below 0"
    return f"{text}; buys when the histogram crosses above 0"


STRATEGY = Strategy(
    id="macd",
    name="MACD 12/26/9",
    style=Style.MOMENTUM,
    params={"fast": FAST, "slow": SLOW, "signal": SIGNAL},
    live_since=date(2026, 12, 22),
    summary="Buy when the MACD histogram (MACD minus its 9-day signal) crosses "
    "above 0; sell when it crosses below.",
    source=Source(
        title="MACD Strategy (built-in)",
        author="TradingView",
        url="https://www.tradingview.com/support/",
    ),
    differs="TradingView's built-in strategy goes long and short; ours is long "
    "only, flat after a cross below 0.",
    compute=compute,
    explain=explain,
)
