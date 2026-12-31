import math

import numpy as np
import pandas as pd
import pytest

from strategylab.indicators import (
    atr,
    atr_simple,
    crossed_above,
    crossed_below,
    ema,
    linreg,
    rma,
    rsi,
    stdev,
    true_range,
)


def test_rma_seeds_with_the_simple_mean_then_smooths() -> None:
    out = rma(pd.Series([1.0, 2, 3, 4, 5]), 3).tolist()
    assert math.isnan(out[0])
    assert math.isnan(out[1])
    assert out[2] == pytest.approx(2)
    assert out[3] == pytest.approx((2 * 2 + 4) / 3)
    assert out[4] == pytest.approx((out[3] * 2 + 5) / 3)


def test_rma_skips_leading_gaps() -> None:
    out = rma(pd.Series([math.nan, 2.0, 4.0, 6.0]), 2)
    assert out.tolist()[2] == pytest.approx(3)
    assert out.tolist()[3] == pytest.approx(4.5)


def test_ema_uses_two_over_n_plus_one() -> None:
    out = ema(pd.Series([1.0, 2, 3, 4, 5]), 3)
    assert out.tolist()[2:] == pytest.approx([2, 3, 4])


def test_rsi_follows_wilder() -> None:
    out = rsi(pd.Series([10.0, 11, 10.5, 11.5]), 2).tolist()
    assert math.isnan(out[1])
    assert out[2] == pytest.approx(100 - 100 / 3)
    assert out[3] == pytest.approx(100 - 100 / 7)


def test_rsi_ends() -> None:
    assert rsi(pd.Series([1.0, 2, 3, 4]), 2).iloc[-1] == 100
    assert rsi(pd.Series([4.0, 3, 2, 1]), 2).iloc[-1] == 0


def test_true_range_and_atr() -> None:
    frame = pd.DataFrame(
        {
            "high": [11.0, 12, 15],
            "low": [9.0, 10, 13],
            "close": [10.0, 11, 14],
        }
    )
    assert true_range(frame).tolist() == [2, 2, 4]
    assert atr(frame, 2).tolist()[1:] == pytest.approx([2, 3])
    assert atr_simple(frame, 2).tolist()[1:] == pytest.approx([2, 3])


def test_stdev_is_the_population_one() -> None:
    out = stdev(pd.Series([1.0, 2, 3, 4]), 4)
    assert out.iloc[-1] == pytest.approx(np.std([1, 2, 3, 4]))


def test_linreg_is_the_fitted_value_on_the_last_bar() -> None:
    values = pd.Series([1.0, 4, 2, 8, 5])
    slope, intercept = np.polyfit(np.arange(5), values.to_numpy(), 1)
    assert linreg(values, 5).iloc[-1] == pytest.approx(intercept + slope * 4)
    assert linreg(pd.Series([3.0, 5, 7]), 3).iloc[-1] == pytest.approx(7)


def test_crosses_need_the_previous_bar_on_the_other_side() -> None:
    a = np.array([1.0, 1.0, 3.0, 1.0])
    b = np.array([2.0, 2.0, 2.0, 2.0])
    assert [crossed_above(a, b, i) for i in range(4)] == [False, False, True, False]
    assert [crossed_below(a, b, i) for i in range(4)] == [False, False, False, True]
    assert not crossed_above(np.array([math.nan, 3.0]), b[:2], 1)
