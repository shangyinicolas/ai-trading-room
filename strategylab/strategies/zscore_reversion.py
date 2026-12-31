from datetime import date

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.indicators import sma, stdev
from strategylab.models import Style

WINDOW = 80
ENTRY_Z = -2.0
COOLDOWN = 5


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    close_s = col(frame, "close")
    mean_s, spread_s = sma(close_s, WINDOW), stdev(close_s, WINDOW)
    score_s = (close_s - mean_s) / spread_s.where(spread_s > 0)
    score, mean, spread = arrays(score_s, mean_s, spread_s)
    size = len(frame)
    ready = ~np.isnan(score)
    hold = np.zeros(size, dtype=bool)
    holding = False
    exited_at = -COOLDOWN - 1
    for i in range(size):
        if not ready[i]:
            continue
        if holding:
            if score[i] >= 0:
                holding = False
                exited_at = i
        elif score[i] < ENTRY_Z and i - exited_at > COOLDOWN:
            holding = True
        hold[i] = holding
    level = np.where(hold, mean, mean + ENTRY_Z * spread)
    return result(frame, ready, hold, level, z=score)


def explain(row: Row, hold: bool) -> str:
    if hold:
        return (
            f"z-score {row['z']:+.2f}; exits at the 80-day mean {price(row['level'])}"
        )
    return (
        f"z-score {row['z']:+.2f}; buys below z {ENTRY_Z:.1f}, about "
        f"{price(row['level'])}, unless an exit was in the last {COOLDOWN} bars"
    )


STRATEGY = Strategy(
    id="zscore_reversion",
    name="Z-score reversion",
    style=Style.MEAN_REVERSION,
    params={"window": WINDOW, "entry_z": ENTRY_Z, "cooldown_bars": COOLDOWN},
    live_since=date(2026, 12, 22),
    summary="z = (close minus the 80-day SMA) over the 80-day standard deviation. "
    "Buy below -2, sell at 0 or above, then wait 5 bars before buying again.",
    source=Source(
        title="Buy Sell Strategy With Z-Score [TradeDots]",
        author="TradeDots",
        url="https://www.tradingview.com/script/tb0HYAkd-Buy-Sell-Strategy-With-Z-Score-TradeDots/",
    ),
    differs="The original defaults to an 80 window and a 2.8 threshold on EURUSD "
    "1-hour bars with no stated exit. We keep 80, lower the threshold to 2.0 for "
    "daily stocks, add the exit at z 0 or above, and trade long only.",
    compute=compute,
    explain=explain,
)
