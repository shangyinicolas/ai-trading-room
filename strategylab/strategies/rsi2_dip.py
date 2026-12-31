from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.indicators import atr_simple, rsi, sma
from strategylab.models import Style

RSI_PERIOD = 2
ENTRY_BELOW = 10.0
TREND = 200
EXIT_SMA = 5
MAX_BARS = 20
ATR_PERIOD = 10
STOP_ATR = 3.0


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    close_s = col(frame, "close")
    trend_s, exit_s, rsi_s = (
        sma(close_s, TREND),
        sma(close_s, EXIT_SMA),
        rsi(close_s, RSI_PERIOD),
    )
    close, trend, exit_line, strength, width = arrays(
        close_s, trend_s, exit_s, rsi_s, atr_simple(frame, ATR_PERIOD)
    )
    size = len(frame)
    ready = ~np.isnan(trend) & ~np.isnan(strength) & ~np.isnan(width)
    hold = np.zeros(size, dtype=bool)
    stop_line = np.full(size, np.nan)
    holding = False
    entered_at = 0
    stop = np.nan
    for i in range(size):
        if not ready[i]:
            continue
        if holding:
            if close[i] > exit_line[i] or i - entered_at >= MAX_BARS or close[i] < stop:
                holding = False
        elif strength[i] < ENTRY_BELOW and close[i] > trend[i]:
            holding = True
            entered_at = i
            stop = close[i] - STOP_ATR * width[i]
        hold[i] = holding
        stop_line[i] = stop if holding else np.nan
    level = np.where(hold, exit_line, trend)
    return result(
        frame,
        ready,
        hold,
        level,
        close=close,
        rsi2=strength,
        sma5=exit_line,
        sma200=trend,
        stop=stop_line,
    )


def explain(row: Row, hold: bool) -> str:
    text = (
        f"RSI(2) {row['rsi2']:.1f}, close {price(row['close'])}, "
        f"5-day SMA {price(row['sma5'])}, 200-day SMA {price(row['sma200'])}"
    )
    if hold:
        return (
            f"{text}; exits on a close above the 5-day SMA, after {MAX_BARS} "
            f"closes, or on a close below the stop {price(row['stop'])}"
        )
    return f"{text}; buys when RSI(2) is under {ENTRY_BELOW:.0f} above the 200-day SMA"


STRATEGY = Strategy(
    id="rsi2_dip",
    name="RSI(2) dip above SMA200",
    style=Style.MEAN_REVERSION,
    params={
        "rsi_period": RSI_PERIOD,
        "entry_below": ENTRY_BELOW,
        "trend_sma": TREND,
        "exit_sma": EXIT_SMA,
        "max_bars": MAX_BARS,
        "atr_period": ATR_PERIOD,
        "stop_atr": STOP_ATR,
    },
    live_since=date(2026, 12, 22),
    summary="Buy when RSI(2) is under 10 and the close is above the 200-day SMA. "
    "Sell on the first close above the 5-day SMA, after 20 closes, or on a close "
    "3 ATR(10) below the entry close.",
    source=Source(
        title="RSI(2) Dip Above SMA200 - Signals",
        author="KruegerAlgorithms",
        url="https://www.tradingview.com/script/cj2GstWg/",
    ),
    differs="Larry Connors' rule as the script implements it. Long only; the "
    "stop is checked on the close and filled at the next open.",
    compute=compute,
    explain=explain,
)
