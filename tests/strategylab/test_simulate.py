import dataclasses
from datetime import date

import numpy as np
import pandas as pd
import pytest

from strategylab.base import Source, Strategy, col, result
from strategylab.models import Style
from strategylab.simulate import Market, run
from tests.strategylab.bars import frame


def always(data: pd.DataFrame) -> pd.DataFrame:
    ones = np.ones(len(data), dtype=bool)
    return result(data, ones, ones, np.nan)


HOLD_ALL = Strategy(
    id="hold_all",
    name="Hold all",
    style=Style.TREND,
    params={"x": 1},
    live_since=date(2024, 1, 1),
    summary="s",
    source=Source(title="t", author="a", url="https://www.tradingview.com/x/"),
    differs="d",
    compute=always,
    explain=lambda row, hold: "",
)

A = [100.0, 100, 110, 121, 121, 121, 121, 121, 121]
B = [100.0] * 9
SPY = [100.0] * 6 + [101.0] * 3


def market() -> Market:
    return Market(
        frames={"A": frame(A, opens=A), "B": frame(B, opens=B)},
        spy_open=col(frame(SPY, opens=SPY), "open"),
    )


def test_holding_from_the_next_open_after_costs() -> None:
    _, live = run(HOLD_ALL, market(), cost_bps=10, backtest_days=250)
    # Day 1 opens the position (10 bp each), A gains 10% on days 1 and 2.
    expected = (1 + (0.1 - 0.001 - 0.001) / 2) * (1 + 0.1 / 2) - 1
    assert live.days == 8
    assert live.total_return == pytest.approx(expected, abs=1e-6)
    assert live.pool_return == pytest.approx(1.05 * 1.05 - 1, abs=1e-6)
    assert live.spy_return == pytest.approx(0.01, abs=1e-6)
    assert live.max_drawdown == 0
    assert live.score == pytest.approx(expected / 0.01, abs=1e-4)
    assert live.avg_exposure == pytest.approx(7 / 8)
    assert (live.entries, live.matured, live.hits) == (2, 2, 1)
    assert live.hit_rate == 0.5
    assert live.start == date(2024, 1, 1)


def test_backtest_and_live_windows_split_at_live_since() -> None:
    strategy = dataclasses.replace(HOLD_ALL, live_since=date(2024, 1, 5))
    backtest, live = run(strategy, market(), cost_bps=0, backtest_days=3)
    assert (backtest.start, backtest.end, backtest.days) == (
        date(2024, 1, 2),
        date(2024, 1, 4),
        3,
    )
    assert backtest.total_return == pytest.approx(1.05 * 1.05 - 1)
    assert backtest.entries == 2
    assert (live.start, live.days, live.entries) == (date(2024, 1, 5), 4, 0)
    assert live.total_return == 0


def test_a_future_start_has_an_empty_live_window() -> None:
    strategy = dataclasses.replace(HOLD_ALL, live_since=date(2030, 1, 1))
    backtest, live = run(strategy, market(), cost_bps=10, backtest_days=250)
    assert live.days == 0
    assert live.total_return is None
    assert live.hit_rate is None
    assert backtest.days == 8


def test_drawdown_counts_from_the_peak() -> None:
    falling = [100.0, 100, 120, 90, 90, 90, 90]
    flat = [100.0] * 7
    m = Market(
        frames={"A": frame(falling, opens=falling)},
        spy_open=col(frame(flat, opens=flat), "open"),
    )
    _, live = run(HOLD_ALL, m, cost_bps=0, backtest_days=0)
    assert live.max_drawdown == pytest.approx(0.25)
    assert live.total_return == pytest.approx(-0.1)


def test_a_symbol_without_a_price_that_day_is_left_out() -> None:
    gappy = frame(A, opens=A).drop(frame(A).index[3])
    m = Market(
        frames={"A": gappy, "B": frame(B, opens=B)},
        spy_open=col(frame(SPY, opens=SPY), "open"),
    )
    _, live = run(HOLD_ALL, m, cost_bps=0, backtest_days=0)
    assert live.days == 8
    assert live.total_return is not None
