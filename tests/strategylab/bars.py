"""Synthetic daily bars for the strategy library tests; no network."""

from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal

import numpy as np
import pandas as pd

from mcp_servers.data.models import Bar, Bars
from strategylab.base import NY

AS_OF = datetime(2026, 12, 22, 22, 0, tzinfo=UTC)


def frame(
    closes: Sequence[float] | np.ndarray,
    *,
    start: str = "2024-01-01",
    spread: float = 0.01,
    opens: Sequence[float] | np.ndarray | None = None,
) -> pd.DataFrame:
    """Weekday bars: high and low ``spread`` around the close."""
    close = np.asarray(closes, dtype=float)
    open_ = close if opens is None else np.asarray(opens, dtype=float)
    days = pd.bdate_range(start, periods=len(close), tz=NY)
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) * (1 + spread),
            "low": np.minimum(open_, close) * (1 - spread),
            "close": close,
        },
        index=days,
    )


def random_walk(n: int, seed: int, drift: float = 0.0005) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))
    opens = close * (1 + rng.normal(0, 0.003, n))
    return frame(close, opens=opens)


def _usd(value: float) -> Decimal:
    return Decimal(str(round(value, 4)))


def to_bars(symbol: str, data: pd.DataFrame) -> Bars:
    return Bars(
        symbol=symbol,
        bars=tuple(
            Bar(
                day=date(ts.year, ts.month, ts.day),
                open_usd=_usd(o),
                high_usd=_usd(h),
                low_usd=_usd(lo),
                close_usd=_usd(c),
                volume=1000,
            )
            for ts, o, h, lo, c in zip(
                data.index,
                data["open"],
                data["high"],
                data["low"],
                data["close"],
                strict=True,
            )
        ),
        as_of=AS_OF,
        source="yfinance",
    )
