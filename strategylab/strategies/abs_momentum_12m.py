from datetime import date

import numpy as np
import pandas as pd
from pandas.tseries.offsets import BDay

from strategylab.base import Row, Source, Strategy, arrays, col, price, result
from strategylab.models import Style

LOOKBACK = 252


def _month_ends(index: pd.DatetimeIndex) -> np.ndarray:
    """The last bar of each month. The newest bar counts when the next weekday
    is in a new month; a month ending on a holiday is seen one bar late."""
    months = index.month.to_numpy()
    ends = np.zeros(len(index), dtype=bool)
    if len(index) == 0:
        return ends
    ends[:-1] = months[:-1] != months[1:]
    ends[-1] = (index[-1] + BDay(1)).month != index[-1].month
    return ends


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    close = col(frame, "close")
    base = close.shift(LOOKBACK)
    change, base_close = arrays(close / base - 1, base)
    ends = _month_ends(pd.DatetimeIndex(frame.index))
    ready = ~np.isnan(change)
    hold = np.zeros(len(frame), dtype=bool)
    holding = False
    for i in range(len(frame)):
        if ready[i] and ends[i]:
            holding = bool(change[i] > 0)
        hold[i] = holding
    return result(frame, ready, hold, base_close, change=change, month_end=ends)


def explain(row: Row, hold: bool) -> str:
    text = f"12-month return {row['change'] * 100:+.1f}% (base {price(row['level'])})"
    if row["month_end"]:
        return f"{text}; checked today, the last session of the month"
    return f"{text}; next check on the last session of the month"


STRATEGY = Strategy(
    id="abs_momentum_12m",
    name="12-month absolute momentum",
    style=Style.MOMENTUM,
    params={"lookback_sessions": LOOKBACK, "hurdle": 0},
    live_since=date(2026, 12, 22),
    summary="On the last session of each month, hold for the next month if the "
    "12-month return (252 sessions) is above 0, otherwise stay flat.",
    source=Source(
        title="12-Month Absolute Momentum",
        author="fly_coolbot",
        url="https://www.tradingview.com/script/VQitbpmM/",
    ),
    differs="The script's default hurdle is the 3-month T-bill yield; we use its "
    "0% option.",
    compute=compute,
    explain=explain,
)
