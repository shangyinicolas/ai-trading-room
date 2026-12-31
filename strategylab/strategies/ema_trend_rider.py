from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.indicators import atr, crossed_above, crossed_below, ema
from strategylab.models import Style

FAST = 20
SLOW = 50
FILTER = 200
ATR_PERIOD = 14
STOP_ATR = 3.0


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    fast_s, slow_s, filt_s = (ema(col(frame, "close"), n) for n in (FAST, SLOW, FILTER))
    close, fast, slow, filt, width = arrays(
        col(frame, "close"), fast_s, slow_s, filt_s, atr(frame, ATR_PERIOD)
    )
    size = len(frame)
    ready = ~np.isnan(filt) & ~np.isnan(width)
    hold = np.zeros(size, dtype=bool)
    stop_line = np.full(size, np.nan)
    holding = False
    stop = np.nan
    for i in range(size):
        if not ready[i]:
            continue
        if holding:
            if crossed_below(fast, slow, i) or close[i] < stop:
                holding = False
        elif crossed_above(fast, slow, i) and close[i] > filt[i]:
            holding = True
            stop = close[i] - STOP_ATR * width[i]
        hold[i] = holding
        stop_line[i] = stop if holding else np.nan
    level = np.where(hold, stop_line, slow)
    return result(frame, ready, hold, level, ema20=fast, ema50=slow, ema200=filt)


def explain(row: Row, hold: bool) -> str:
    text = (
        f"EMA20 {price(row['ema20'])}, EMA50 {price(row['ema50'])}, "
        f"EMA200 {price(row['ema200'])}"
    )
    if hold:
        return (
            f"{text}; exits when EMA20 crosses under EMA50 or on a close below "
            f"the stop {price(row['level'])}"
        )
    return f"{text}; buys when EMA20 crosses above EMA50 with the close above EMA200"


STRATEGY = Strategy(
    id="ema_trend_rider",
    name="EMA 20/50 trend rider",
    style=Style.TREND,
    params={
        "fast": FAST,
        "slow": SLOW,
        "filter": FILTER,
        "atr_period": ATR_PERIOD,
        "stop_atr": STOP_ATR,
    },
    live_since=date(2026, 12, 22),
    summary="Buy when EMA20 crosses above EMA50 with the close above EMA200; sell "
    "when EMA20 crosses back under, or on a close 3 ATR(14) below the entry close.",
    source=Source(
        title="Gold Trend Rider: EMA 20/50 with 200 EMA filter",
        author="aleksandr0x",
        url="https://www.tradingview.com/script/nhbKB3Ps-Gold-Trend-Rider-EMA-20-50-with-200-EMA-filter/",
    ),
    differs="Written for gold on 1-hour bars; used here on daily US stocks and "
    "ETFs. The stop is checked on the close and filled at the next open.",
    compute=compute,
    explain=explain,
)
