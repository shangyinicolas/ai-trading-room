"""Technical indicators on Decimal prices; None when there is too little data.

RSI and ATR use simple averages over the window (Cutler's RSI), which keeps
them reproducible from the bars the role was shown.
"""

from collections.abc import Sequence
from decimal import Decimal

from mcp_servers.data.models import Bar

_ZERO = Decimal(0)
_HUNDRED = Decimal(100)


def sma(closes: Sequence[Decimal], n: int) -> Decimal | None:
    if len(closes) < n or n <= 0:
        return None
    return sum(closes[-n:], _ZERO) / n


def rsi(closes: Sequence[Decimal], n: int = 14) -> Decimal | None:
    if len(closes) < n + 1:
        return None
    changes = [b - a for a, b in zip(closes[-n - 1 : -1], closes[-n:], strict=True)]
    gain = sum((c for c in changes if c > 0), _ZERO) / n
    loss = sum((-c for c in changes if c < 0), _ZERO) / n
    if gain == 0 and loss == 0:
        return Decimal(50)
    if loss == 0:
        return _HUNDRED
    return _HUNDRED - _HUNDRED / (1 + gain / loss)


def atr(bars: Sequence[Bar], n: int = 14) -> Decimal | None:
    """Average true range in USD; the default stop is 2 ATR below entry."""
    if len(bars) < n + 1:
        return None
    ranges: list[Decimal] = []
    for previous, bar in zip(bars[-n - 1 : -1], bars[-n:], strict=True):
        ranges.append(
            max(
                bar.high_usd - bar.low_usd,
                abs(bar.high_usd - previous.close_usd),
                abs(bar.low_usd - previous.close_usd),
            )
        )
    return sum(ranges, _ZERO) / n


def returns_pct(closes: Sequence[Decimal], days: int) -> Decimal | None:
    """Change over ``days`` sessions as a fraction (0.21 for 21%)."""
    if len(closes) < days + 1 or days <= 0:
        return None
    start = closes[-days - 1]
    return None if start == 0 else (closes[-1] - start) / start


def volume_ratio(bars: Sequence[Bar], n: int = 20) -> Decimal | None:
    """Latest volume against the average of the ``n`` sessions before it."""
    if len(bars) < n + 1:
        return None
    average = Decimal(sum(b.volume for b in bars[-n - 1 : -1])) / n
    return None if average == 0 else Decimal(bars[-1].volume) / average
