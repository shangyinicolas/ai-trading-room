"""Indicators on float series, written to match TradingView's Pine built-ins.

The data server's RSI and ATR use simple averages (Cutler); the strategies
follow their published scripts, which use Pine's ``ta.rma`` and ``ta.ema``.
"""

import math
from typing import cast

import numpy as np
import pandas as pd


def _seeded(values: pd.Series, n: int, alpha: float) -> pd.Series:
    """Pine's recursive averages: the simple mean of the first ``n`` values,
    then ``alpha * value + (1 - alpha) * previous``. NaN until seeded."""
    data = values.to_numpy(dtype=float)
    out = np.full(len(data), math.nan)
    total = 0.0
    seen = 0
    previous = math.nan
    for i, value in enumerate(data):
        if math.isnan(value):
            continue
        if seen < n:
            total += value
            seen += 1
            if seen == n:
                previous = total / n
                out[i] = previous
            continue
        previous = alpha * value + (1 - alpha) * previous
        out[i] = previous
    return pd.Series(out, index=values.index)


def rma(values: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (``ta.rma``)."""
    return _seeded(values, n, 1 / n)


def ema(values: pd.Series, n: int) -> pd.Series:
    return _seeded(values, n, 2 / (n + 1))


def sma(values: pd.Series, n: int) -> pd.Series:
    return cast(pd.Series, values.rolling(n).mean())


def stdev(values: pd.Series, n: int) -> pd.Series:
    """Population standard deviation, as ``ta.stdev`` computes it."""
    return cast(pd.Series, values.rolling(n).std(ddof=0))


def true_range(frame: pd.DataFrame) -> pd.Series:
    """High minus low on the first bar, where there is no previous close."""
    high = cast(pd.Series, frame["high"])
    low = cast(pd.Series, frame["low"])
    previous = cast(pd.Series, frame["close"]).shift(1)
    ranges = pd.concat(
        [high - low, (high - previous).abs(), (low - previous).abs()], axis=1
    )
    return cast(pd.Series, ranges.max(axis=1, skipna=True))


def atr(frame: pd.DataFrame, n: int) -> pd.Series:
    """``ta.atr``: true range smoothed with ``ta.rma``."""
    return rma(true_range(frame), n)


def atr_simple(frame: pd.DataFrame, n: int) -> pd.Series:
    """Average true range as a plain mean over ``n`` bars."""
    return sma(true_range(frame), n)


def rsi(close: pd.Series, n: int) -> pd.Series:
    """``ta.rsi``: 100 when nothing fell, 0 when nothing rose."""
    change = close.diff()
    gain = rma(change.clip(lower=0), n).to_numpy()
    loss = rma((-change).clip(lower=0), n).to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        value = 100 - 100 / (1 + gain / loss)
    value = np.where(loss == 0, 100.0, np.where(gain == 0, 0.0, value))
    value = np.where(np.isnan(gain) | np.isnan(loss), math.nan, value)
    return pd.Series(value, index=close.index)


def linreg(values: pd.Series, n: int) -> pd.Series:
    """``ta.linreg(values, n, 0)``: the least-squares line's value on the last bar."""
    x = np.arange(n, dtype=float)
    x_mean = x.mean()
    x_var = ((x - x_mean) ** 2).sum()

    def fitted(window: np.ndarray) -> float:
        slope = ((x - x_mean) * (window - window.mean())).sum() / x_var
        return float(window.mean() + slope * (n - 1 - x_mean))

    return cast(pd.Series, values.rolling(n).apply(fitted, raw=True))


def crossed_above(a: np.ndarray, b: np.ndarray, i: int) -> bool:
    """``ta.crossover`` at bar ``i``; False where either side is missing."""
    if i == 0:
        return False
    return bool(a[i] > b[i] and a[i - 1] <= b[i - 1])


def crossed_below(a: np.ndarray, b: np.ndarray, i: int) -> bool:
    if i == 0:
        return False
    return bool(a[i] < b[i] and a[i - 1] >= b[i - 1])
