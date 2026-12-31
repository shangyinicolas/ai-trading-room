"""The shadow ledger: each strategy holds an equal share of every pool symbol
it signals, open to open, after costs. Nothing
here places an order."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import numpy as np
import pandas as pd

from strategylab.base import NY, Strategy
from strategylab.models import WindowStats

HIT_HORIZON = 5
MIN_DRAWDOWN = 0.01
_DIGITS = 6


@dataclass(frozen=True)
class Market:
    """Bars per pool symbol and SPY's opens, whose sessions set the calendar."""

    frames: Mapping[str, pd.DataFrame]
    spy_open: pd.Series

    @property
    def days(self) -> pd.DatetimeIndex:
        return pd.DatetimeIndex(self.spy_open.index)

    def opens(self) -> pd.DataFrame:
        return pd.DataFrame(
            {s: f["open"].reindex(self.days) for s, f in self.frames.items()},
            index=self.days,
        )


def _positions(strategy: Strategy, market: Market) -> pd.DataFrame:
    """1.0 on the sessions a symbol is held: the signal from the close before."""
    held = {}
    for symbol, frame in market.frames.items():
        hold = strategy.compute(frame)["hold"].astype(float)
        held[symbol] = hold.reindex(market.days).shift(1).fillna(0.0)
    return pd.DataFrame(held, index=market.days)


def _round(value: float | None) -> float | None:
    if value is None or math.isnan(value):
        return None
    return round(value, _DIGITS)


def _compound(daily: pd.Series) -> float | None:
    return float((1 + daily).prod() - 1) if len(daily) else None


def _drawdown(daily: pd.Series) -> float | None:
    if not len(daily):
        return None
    equity = (1 + daily).cumprod()
    peak = equity.cummax().clip(lower=1.0)
    return float((1 - equity / peak).max())


def run(
    strategy: Strategy,
    market: Market,
    *,
    cost_bps: float,
    backtest_days: int,
) -> tuple[WindowStats, WindowStats]:
    """The backtest window (``backtest_days`` sessions before ``live_since``)
    and the live shadow window (``live_since`` onward)."""
    opens = market.opens()
    returns = opens.shift(-1) / opens - 1
    spy = cast(pd.Series, market.spy_open.shift(-1) / market.spy_open - 1)
    position = _positions(strategy, market)
    traded = position.diff().abs().fillna(position)
    net = position * returns - traded * cost_bps / 10_000
    priced = returns.notna()
    usable = spy.notna() & priced.any(axis=1)
    days = market.days[usable.to_numpy()]
    portfolio = net.where(priced).mean(axis=1)
    pool = returns.mean(axis=1)
    exposure = position.where(priced).mean(axis=1)
    live_from = pd.Timestamp(strategy.live_since, tz=NY)
    live_days = days[days >= live_from]
    test_days = days[days < live_from][-backtest_days:] if backtest_days else days[:0]
    entries = _entries(position, opens, market.spy_open)
    backtest = _stats(test_days, portfolio, pool, spy, exposure, entries)
    live = _stats(live_days, portfolio, pool, spy, exposure, entries)
    return backtest, live


@dataclass(frozen=True)
class _Entry:
    day: pd.Timestamp
    relative: float | None
    """Return over the next ``HIT_HORIZON`` sessions minus SPY's; None until then."""


def _entries(
    position: pd.DataFrame, opens: pd.DataFrame, spy_open: pd.Series
) -> list[_Entry]:
    found: list[_Entry] = []
    spy = spy_open.to_numpy(dtype=float)
    for symbol in position.columns:
        held = position[symbol].to_numpy()
        price = opens[symbol].to_numpy(dtype=float)
        for i in range(1, len(held)):
            if not (held[i] and not held[i - 1]):
                continue
            exit_ = i + HIT_HORIZON
            relative = None
            if exit_ < len(held) and not np.isnan([price[i], price[exit_]]).any():
                relative = (price[exit_] / price[i] - 1) - (spy[exit_] / spy[i] - 1)
                if math.isnan(relative):
                    relative = None
            found.append(_Entry(position.index[i], relative))
    return found


def _stats(
    window: pd.DatetimeIndex,
    portfolio: pd.Series,
    pool: pd.Series,
    spy: pd.Series,
    exposure: pd.Series,
    entries: list[_Entry],
) -> WindowStats:
    if not len(window):
        return WindowStats(
            start=None,
            end=None,
            days=0,
            total_return=None,
            pool_return=None,
            spy_return=None,
            max_drawdown=None,
            avg_exposure=None,
            entries=0,
            matured=0,
            hits=0,
            hit_rate=None,
            score=None,
        )
    daily = portfolio.loc[window].fillna(0.0)
    total = _compound(daily)
    drawdown = _drawdown(daily)
    first, last = cast(pd.Timestamp, window[0]), cast(pd.Timestamp, window[-1])
    inside = [e for e in entries if first <= e.day <= last]
    matured = [e.relative for e in inside if e.relative is not None]
    hits = sum(1 for r in matured if r > 0)
    score = (
        None
        if total is None or drawdown is None
        else total / max(drawdown, MIN_DRAWDOWN)
    )
    return WindowStats(
        start=first.date(),
        end=last.date(),
        days=len(window),
        total_return=_round(total),
        pool_return=_round(_compound(pool.loc[window].fillna(0.0))),
        spy_return=_round(_compound(spy.loc[window])),
        max_drawdown=_round(drawdown),
        avg_exposure=_round(float(exposure.loc[window].mean())),
        entries=len(inside),
        matured=len(matured),
        hits=hits,
        hit_rate=_round(hits / len(matured)) if matured else None,
        score=_round(score),
    )
