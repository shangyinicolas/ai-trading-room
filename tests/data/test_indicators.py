from datetime import date, timedelta
from decimal import Decimal

from mcp_servers.data.indicators import atr, returns_pct, rsi, sma, volume_ratio
from mcp_servers.data.models import Bar

D = Decimal


def bar(i: int, high: str, low: str, close: str, volume: int = 100) -> Bar:
    return Bar(
        day=date(2026, 1, 1) + timedelta(days=i),
        open_usd=D(close),
        high_usd=D(high),
        low_usd=D(low),
        close_usd=D(close),
        volume=volume,
    )


def test_sma_of_last_n() -> None:
    assert sma([D(1), D(2), D(3), D(4)], 2) == D("3.5")
    assert sma([D(1)], 2) is None


def test_rsi_all_gains_is_100() -> None:
    closes = [D(i) for i in range(1, 17)]
    assert rsi(closes, 14) == D(100)


def test_rsi_flat_is_50() -> None:
    assert rsi([D(5)] * 16, 14) == D(50)


def test_rsi_mixed() -> None:
    # Changes over the last 14: seven +2 and seven -1 -> avg gain 1, avg loss 0.5
    closes = [D(100)]
    for step in [2, -1] * 7:
        closes.append(closes[-1] + step)
    assert rsi(closes, 14) == D(100) - D(100) / (1 + D(2))


def test_rsi_needs_enough_data() -> None:
    assert rsi([D(1)] * 14, 14) is None


def test_atr_uses_true_range_with_previous_close() -> None:
    bars = [bar(0, "10", "9", "10")]
    # Gap up: high 15, low 14, previous close 10 -> true range 5 each day.
    for i in range(1, 15):
        bars.append(bar(i, str(10 + 5 * i), str(9 + 5 * i), str(10 + 5 * i)))
    assert atr(bars, 14) == D(5)


def test_atr_needs_enough_bars() -> None:
    assert atr([bar(0, "2", "1", "1")] * 14, 14) is None


def test_returns_pct() -> None:
    assert returns_pct([D(100), D(110), D(121)], 2) == D("0.21")
    assert returns_pct([D(100)], 1) is None


def test_volume_ratio() -> None:
    bars = [bar(i, "1", "1", "1", volume=100) for i in range(20)]
    bars.append(bar(20, "1", "1", "1", volume=300))
    assert volume_ratio(bars, 20) == D(3)
    assert volume_ratio(bars[:5], 20) is None
