from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from strategylab.base import Strategy, col
from strategylab.strategies import (
    STRATEGIES,
    abs_momentum_12m,
    ema_trend_rider,
    macd,
    pmax,
    rsi2_dip,
    squeeze_momentum,
    supertrend,
    turtle_system1,
    zscore_reversion,
)
from tests.strategylab.bars import frame, random_walk

PACKAGE = Path(__file__).resolve().parents[2] / "strategylab" / "strategies"


def holds(strategy: Strategy, data: pd.DataFrame) -> np.ndarray:
    return strategy.compute(data)["hold"].to_numpy()


# --- the registry ------------------------------------------------------------------


def test_every_module_is_registered_once() -> None:
    modules = {p.stem for p in PACKAGE.glob("*.py") if p.stem != "__init__"}
    ids = [s.id for s in STRATEGIES]
    assert len(ids) == len(set(ids)) == 9
    assert set(ids) == modules


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.id)
def test_metadata_names_its_source_and_difference(strategy: Strategy) -> None:
    assert strategy.source.url.startswith("https://www.tradingview.com/")
    assert strategy.source.title
    assert strategy.source.author
    for text in (
        strategy.name,
        strategy.summary,
        strategy.differs,
    ):
        assert text.strip()
        assert "\u2014" not in text
        assert "\u2013" not in text
    assert strategy.params
    assert strategy.live_since >= date(2026, 12, 22)


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.id)
def test_no_look_ahead(strategy: Strategy) -> None:
    """A day's signal is the same whether or not later bars exist."""
    data = random_walk(520, seed=3)
    full = strategy.compute(data)
    for cut in (300, 410, 519):
        part = strategy.compute(data.iloc[:cut])
        for column in ("ready", "hold", "level"):
            pd.testing.assert_series_equal(
                col(part, column), col(full, column).iloc[:cut], check_names=False
            )


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.id)
def test_never_holds_before_it_is_ready(strategy: Strategy) -> None:
    out = strategy.compute(random_walk(400, seed=5, drift=0.003))
    hold, ready = col(out, "hold"), col(out, "ready")
    assert not bool((hold & ~ready).any())
    assert bool(ready.iloc[-1])
    assert bool(hold.any())


@pytest.mark.parametrize("strategy", STRATEGIES, ids=lambda s: s.id)
def test_short_history_is_not_ready(strategy: Strategy) -> None:
    out = strategy.compute(random_walk(9, seed=1))
    assert not bool(col(out, "ready").any())
    assert not bool(col(out, "hold").any())


# --- each rule ---------------------------------------------------------------------


def test_turtle_buys_a_20_day_high_and_sells_a_10_day_low() -> None:
    closes = [100.0] * 30 + [105, 106, 107] + [100.0] * 3 + [90]
    hold = holds(turtle_system1.STRATEGY, frame(closes))
    assert not hold[29]
    assert hold[30:36].all()
    assert not hold[36]


def test_turtle_level_is_the_line_tomorrow_is_measured_against() -> None:
    closes = [100.0] * 30 + [105]
    out = turtle_system1.STRATEGY.compute(frame(closes))
    assert out["level"].iloc[29] == pytest.approx(101)
    assert out["level"].iloc[30] == pytest.approx(99)


def _uptrend(n: int = 260) -> list[float]:
    return list(100 * np.exp(np.linspace(0, 0.3, n)))


def test_rsi2_dip_buys_a_pullback_above_the_200_day() -> None:
    closes = _uptrend()
    last = closes[-1]
    closes += [last * 0.98, last * 0.96, last * 1.02]
    hold = holds(rsi2_dip.STRATEGY, frame(closes))
    assert not hold[259]
    assert hold[261]
    assert not hold[262]


def test_rsi2_dip_exits_after_20_closes() -> None:
    closes = _uptrend()
    last = closes[-1]
    closes += [last * 0.98, last * 0.96] + [last * 0.955] * 25
    hold = holds(rsi2_dip.STRATEGY, frame(closes))
    entry = int(np.argmax(hold))
    assert hold[entry]
    assert hold[entry + 19]
    assert not hold[entry + 20]


def test_rsi2_dip_stop_is_checked_on_the_close() -> None:
    closes = _uptrend()
    last = closes[-1]
    closes += [last * 0.98, last * 0.96, last * 0.7]
    out = rsi2_dip.STRATEGY.compute(frame(closes))
    assert out["hold"].iloc[261]
    assert out["stop"].iloc[261] < last * 0.96
    assert not out["hold"].iloc[262]


def _wave(n: int, size: float = 0.02) -> list[float]:
    return [100 * (1 + size * np.sin(i / 3)) for i in range(n)]


def test_zscore_buys_two_deviations_down_and_sells_at_the_mean() -> None:
    closes = [*_wave(120), 88.0, 87.0, 101.0, 88.0, 88.0]
    out = zscore_reversion.STRATEGY.compute(frame(closes))
    hold = out["hold"].to_numpy()
    assert out["z"].iloc[120] < -2
    assert hold[120]
    assert hold[121]
    assert not hold[122]
    # A fresh dip right after the exit waits out the cooldown.
    assert out["z"].iloc[123] < -2
    assert not hold[123]
    assert not hold[124]


def test_macd_holds_while_the_histogram_is_above_zero() -> None:
    closes = list(np.linspace(150, 100, 80)) + list(np.linspace(100, 140, 40))
    out = macd.STRATEGY.compute(frame(closes))
    hist = out["histogram"].to_numpy()
    hold = out["hold"].to_numpy()
    first_up = next(i for i in range(1, 120) if hist[i] > 0 and hist[i - 1] <= 0)
    assert not hold[first_up - 1]
    assert (hold[first_up:] == (hist[first_up:] > 0)).all()
    assert hold[first_up]


def test_abs_momentum_only_changes_on_the_last_session_of_a_month() -> None:
    closes = list(np.linspace(100, 150, 270)) + list(np.linspace(150, 90, 60))
    data = frame(closes)
    out = abs_momentum_12m.STRATEGY.compute(data)
    changes = out["hold"].astype(int).diff().fillna(0).to_numpy() != 0
    for i in np.flatnonzero(changes):
        assert out["month_end"].iloc[i]
        assert data.index[i].month != data.index[i + 1].month
    assert out["hold"].iloc[275]
    assert not out["hold"].iloc[-1]


def test_supertrend_and_pmax_follow_the_trend() -> None:
    closes = list(np.linspace(100, 160, 80)) + list(np.linspace(160, 100, 60))
    data = frame(closes)
    for strategy in (supertrend.STRATEGY, pmax.STRATEGY):
        out = strategy.compute(data)
        assert out["hold"].iloc[75], strategy.id
        assert not out["hold"].iloc[-1], strategy.id
        assert out["level"].iloc[75] < data["close"].iloc[75], strategy.id


def test_supertrend_line_is_below_the_close_in_an_uptrend() -> None:
    data = frame(list(np.linspace(100, 160, 80)))
    out = supertrend.STRATEGY.compute(data)
    assert out["level"].iloc[-1] < data["close"].iloc[-1]


def test_ema_rider_needs_the_200_ema_filter() -> None:
    base = list(100 * np.exp(np.linspace(0, 0.5, 260)))
    dip = list(np.linspace(base[-1], base[-1] * 0.9, 25))
    rally = list(np.linspace(base[-1] * 0.9, base[-1] * 1.1, 40))
    out = ema_trend_rider.STRATEGY.compute(frame(base + dip + rally))
    fast, slow = out["ema20"].to_numpy(), out["ema50"].to_numpy()
    cross = next(
        i
        for i in range(286, len(out))
        if fast[i] > slow[i] and fast[i - 1] <= slow[i - 1]
    )
    assert out["hold"].iloc[cross]
    assert out["level"].iloc[cross] < out["ema200"].iloc[cross] * 1.2


def test_squeeze_buys_a_release_with_positive_momentum() -> None:
    quiet = [100 + 0.05 * np.sin(i) for i in range(60)]
    breakout = list(np.linspace(100.5, 115, 10))
    out = squeeze_momentum.STRATEGY.compute(frame(quiet + breakout, spread=0.002))
    on = out["squeeze"].to_numpy().astype(bool)
    hold = out["hold"].to_numpy()
    first = int(np.argmax(hold))
    assert hold.any()
    assert on[first - 1]
    assert not on[first]
    assert out["val"].iloc[first] > 0
