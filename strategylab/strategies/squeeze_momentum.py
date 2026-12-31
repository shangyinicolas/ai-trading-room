from datetime import date
from typing import cast

import numpy as np
import pandas as pd

from strategylab.base import Row, Source, Strategy, arrays, col, result
from strategylab.indicators import linreg, sma, stdev, true_range
from strategylab.models import Style

LENGTH = 20
BB_MULT = 2.0
KC_MULT = 1.5


def compute(frame: pd.DataFrame) -> pd.DataFrame:
    close = col(frame, "close")
    basis = sma(close, LENGTH)
    dev = BB_MULT * stdev(close, LENGTH)
    range_ma = sma(true_range(frame), LENGTH)
    squeeze_on = (basis - dev > basis - range_ma * KC_MULT) & (
        basis + dev < basis + range_ma * KC_MULT
    )
    highest = cast(pd.Series, col(frame, "high").rolling(LENGTH).max())
    lowest = cast(pd.Series, col(frame, "low").rolling(LENGTH).min())
    val = linreg(close - ((highest + lowest) / 2 + basis) / 2, LENGTH)
    (momentum,) = arrays(val)
    on = squeeze_on.to_numpy(dtype=bool)
    ready = ~np.isnan(momentum) & ~np.isnan(dev.to_numpy())
    hold = np.zeros(len(frame), dtype=bool)
    holding = False
    for i in range(1, len(frame)):
        if not (ready[i] and ready[i - 1]):
            continue
        if holding:
            holding = not (momentum[i] < momentum[i - 1] or momentum[i] <= 0)
        else:
            holding = bool(on[i - 1] and not on[i] and momentum[i] > 0)
        hold[i] = holding
    return result(frame, ready, hold, np.nan, val=val, squeeze=on.astype(float))


def explain(row: Row, hold: bool) -> str:
    state = "on" if row["squeeze"] else "off"
    text = f"squeeze {state}, momentum {row['val']:+.2f}"
    if hold:
        return f"{text}; exits when momentum falls or turns negative"
    return f"{text}; buys when a squeeze releases with positive momentum"


STRATEGY = Strategy(
    id="squeeze_momentum",
    name="Squeeze Momentum",
    style=Style.MOMENTUM,
    params={"length": LENGTH, "bb_mult": BB_MULT, "kc_mult": KC_MULT},
    live_since=date(2026, 12, 22),
    summary="Bollinger Bands (20, 2) inside Keltner Channels (20, 1.5) is a "
    "squeeze. Buy on the first bar the squeeze releases with positive momentum; "
    "sell when momentum falls or turns negative.",
    source=Source(
        title="Squeeze Momentum Indicator [LazyBear]",
        author="LazyBear",
        url="https://www.tradingview.com/script/nqQ1DT5a-Squeeze-Momentum-Indicator-LazyBear/",
    ),
    differs="The original is an indicator; the entry and exit follow the "
    "author's suggested use. Long only. Bands use the intended 2.0 multiplier; "
    "the script page notes its published code was stuck at 1.5 by a typo.",
    compute=compute,
    explain=explain,
)
