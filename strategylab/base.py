"""What a library strategy is, and the bar frame every rule reads.

A rule reads bars up to and including day t's close and says whether to hold
from day t+1's open; a stop is checked on the close the same way. Changing a
parameter means a new strategy with its own id and ``live_since``, so a live
record never mixes versions.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import cast

import numpy as np
import pandas as pd

from mcp_servers.data.models import Bar
from strategylab.models import Style

NY = "America/New_York"

type Row = Mapping[str, float]
"""One computed day, column name to value."""


@dataclass(frozen=True)
class Source:
    """The public TradingView script a strategy follows."""

    title: str
    author: str
    url: str


@dataclass(frozen=True)
class Strategy:
    id: str
    name: str
    style: Style
    params: Mapping[str, float]
    live_since: date
    """First day of the live shadow record; days before it are backtest only."""
    summary: str
    source: Source
    differs: str
    """How this version differs from the source script."""
    compute: Callable[[pd.DataFrame], pd.DataFrame]
    """Per day: ready (enough history), hold, level (the price that matters
    next, NaN when none does) and the columns ``explain`` reads."""
    explain: Callable[["Row", bool], str]
    """One line on the last day, from its computed row and hold state."""


def frame_from_bars(bars: Sequence[Bar]) -> pd.DataFrame:
    """Daily open, high, low and close as floats, indexed by New York day."""
    return pd.DataFrame(
        {
            "open": [float(b.open_usd) for b in bars],
            "high": [float(b.high_usd) for b in bars],
            "low": [float(b.low_usd) for b in bars],
            "close": [float(b.close_usd) for b in bars],
        },
        index=pd.DatetimeIndex([pd.Timestamp(b.day, tz=NY) for b in bars]),
    ).sort_index()


def result(
    frame: pd.DataFrame,
    ready: np.ndarray,
    hold: np.ndarray,
    level: pd.Series | np.ndarray | float,
    **extra: pd.Series | np.ndarray,
) -> pd.DataFrame:
    """The frame ``Strategy.compute`` returns; never holds before ``ready``."""
    ready = np.asarray(ready, dtype=bool)
    out = pd.DataFrame(
        {
            "ready": ready,
            "hold": np.asarray(hold, dtype=bool) & ready,
            "level": np.broadcast_to(np.asarray(level, dtype=float), len(frame)),
        },
        index=frame.index,
    )
    for name, values in extra.items():
        out[name] = np.asarray(values, dtype=float)
    return out


def col(frame: pd.DataFrame, name: str) -> pd.Series:
    """One column as a Series (pandas' stubs cannot tell it from a frame)."""
    return cast(pd.Series, frame[name])


def price(value: float) -> str:
    return "n/a" if math.isnan(value) else f"{value:.2f}"


def arrays(*series: pd.Series | pd.DataFrame) -> list[np.ndarray]:
    """Float arrays for the bar-by-bar loops."""
    return [np.asarray(s, dtype=float) for s in series]
