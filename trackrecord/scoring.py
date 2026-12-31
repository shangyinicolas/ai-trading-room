"""Score each role's calls: hit rate, relative return and IC per horizon."""

import contextlib
import io
import logging
import math
import os
import warnings
from collections import defaultdict
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import cast

os.environ.setdefault("MPLBACKEND", "Agg")

import pandas as pd

from trackrecord.models import (
    Call,
    CallKind,
    CallOutcome,
    HorizonStats,
    RoleRecord,
    SymbolRecord,
    TrackRecord,
)

logger = logging.getLogger(__name__)

HORIZONS: tuple[int, ...] = (1, 5, 20)
MIN_SAMPLE = 20
BENCHMARK = "SPY"
_NY = "America/New_York"
_BINS = [-1.01, -1e-9, 1e-9, 1.01]
_MIN_IC_SYMBOLS = 3
_KIND_ORDER = {CallKind.ANALYST: 0, CallKind.TRADER: 1, CallKind.FINAL: 2}


@dataclass(frozen=True)
class _Row:
    call: Call
    signal: float
    ret: float
    rel: float | None


def score(
    calls: Sequence[Call],
    opens: pd.DataFrame,
    *,
    computed_at: datetime,
    price_source: str = "yfinance",
    skipped_symbols: Sequence[str] = (),
    horizons: Sequence[int] = HORIZONS,
    min_sample: int = MIN_SAMPLE,
    absolute_symbols: Collection[str] = (BENCHMARK,),
) -> TrackRecord:
    """``absolute_symbols`` (broad index and inverse ETFs) are judged on their
    own move: against SPY they would measure one index against another."""
    absolute = frozenset({BENCHMARK, *absolute_symbols})
    latest: dict[tuple[str, str, object], Call] = {}
    for c in calls:
        key = (c.role_id, c.symbol, c.entry_day)
        if key not in latest or c.made_at > latest[key].made_at:
            latest[key] = c
    by_role: dict[str, list[Call]] = defaultdict(list)
    for c in latest.values():
        by_role[c.role_id].append(c)

    roles = [
        _score_role(rcalls, opens, list(horizons), min_sample, absolute)
        for rcalls in by_role.values()
    ]
    entry_days = [c.entry_day for c in latest.values()]
    roles.sort(key=lambda r: (_KIND_ORDER[CallKind(r.kind)], r.role_id))
    return TrackRecord(
        computed_at=computed_at,
        price_source=price_source,
        horizons=list(horizons),
        min_sample=min_sample,
        roles=roles,
        skipped_symbols=list(skipped_symbols),
        first_entry_day=min(entry_days, default=None),
        last_entry_day=max(entry_days, default=None),
    )


def _score_role(
    rcalls: list[Call],
    opens: pd.DataFrame,
    horizons: list[int],
    min_sample: int,
    absolute: frozenset[str],
) -> RoleRecord:
    per_horizon: list[dict[str, _Row]] = []
    ics: list[float | None] = []
    for n in horizons:
        rows, ic = _mature(rcalls, opens, n, absolute)
        per_horizon.append(rows)
        ics.append(ic)

    def all_stats(symbol: str | None) -> list[HorizonStats]:
        return [
            _stats(
                n,
                [r for r in rows.values() if symbol is None or r.call.symbol == symbol],
                ics[i] if symbol is None else None,
                min_sample,
            )
            for i, (n, rows) in enumerate(zip(horizons, per_horizon, strict=True))
        ]

    symbols = []
    for symbol in sorted({c.symbol for c in rcalls}):
        scalls = sorted(
            (c for c in rcalls if c.symbol == symbol),
            key=lambda c: c.made_at,
            reverse=True,
        )
        outcomes = []
        for c in scalls:
            rets = [
                rows[c.call_id].ret if c.call_id in rows else None
                for rows in per_horizon
            ]
            rels = [
                rows[c.call_id].rel if c.call_id in rows else None
                for rows in per_horizon
            ]
            outcomes.append(
                CallOutcome(
                    meeting_id=c.meeting_id,
                    made_at=c.made_at,
                    entry_day=c.entry_day,
                    label=c.label,
                    signal=float(c.signal),
                    returns=rets,
                    relative=rels,
                    status=[
                        _status(c, opens, n, c.call_id in rows)
                        for n, rows in zip(horizons, per_horizon, strict=True)
                    ],
                )
            )
        symbols.append(
            SymbolRecord(
                symbol=symbol,
                calls=len(scalls),
                horizons=all_stats(symbol),
                outcomes=outcomes,
            )
        )
    return RoleRecord(
        role_id=rcalls[0].role_id,
        kind=str(rcalls[0].kind),
        calls=len(rcalls),
        horizons=all_stats(None),
        symbols=symbols,
    )


def _status(call: Call, opens: pd.DataFrame, n: int, scored: bool) -> str:
    if scored:
        return "scored"
    days = opens.index
    entry = pd.Timestamp(call.entry_day, tz=_NY)
    after_entry = sum(1 for d in days if d > entry)
    return "pending" if after_entry < n else "missing"


def wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = hits / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / denom), min(1.0, (centre + margin) / denom)


def _mature(
    rcalls: list[Call], opens: pd.DataFrame, n: int, absolute: frozenset[str]
) -> tuple[dict[str, _Row], float | None]:
    """Matured rows keyed by call_id, plus the role's mean IC at horizon n."""
    from alphalens import utils

    scorable = [
        c
        for c in rcalls
        if c.symbol in opens.columns
        and pd.Timestamp(c.entry_day, tz=_NY) in opens.index
        and BENCHMARK in opens.columns
        and _has_both_opens(opens, c.symbol, c.entry_day, n)
    ]
    if not scorable:
        return {}, None
    index = pd.MultiIndex.from_tuples(
        [(pd.Timestamp(c.entry_day, tz=_NY), c.symbol) for c in scorable],
        names=["date", "asset"],
    )
    factor = pd.Series([float(c.signal) for c in scorable], index=index).sort_index()
    clean = _clean(factor, opens, n)
    if clean is None or clean.empty:
        return {}, None
    column = utils.get_forward_returns_columns(clean.columns)[0]

    spy = opens[BENCHMARK].shift(-n) / opens[BENCHMARK] - 1
    rows: dict[str, _Row] = {}
    for c in scorable:
        key = (pd.Timestamp(c.entry_day, tz=_NY), c.symbol)
        if key not in clean.index:
            continue
        ret = float(clean.at[key, column])
        spy_ret = spy.get(key[0])
        if spy_ret is None or math.isnan(spy_ret):
            continue
        rel = None if c.symbol in absolute else ret - float(spy_ret)
        rows[c.call_id] = _Row(c, float(c.signal), ret, rel)

    sizes = clean.groupby(level=0)["factor"].transform("size")
    dense = clean.loc[sizes.to_numpy() >= _MIN_IC_SYMBOLS]
    return rows, _mean_ic(dense, column)


def _has_both_opens(opens: pd.DataFrame, symbol: str, entry_day: date, n: int) -> bool:
    """alphalens forward-fills prices; a call needs real entry and exit opens."""
    column = cast(pd.Series, opens[symbol])
    entry = pd.Timestamp(entry_day, tz=_NY)
    return bool(pd.notna(column.at[entry]) and pd.notna(column.shift(-n).at[entry]))


@contextlib.contextmanager
def _quiet_alphalens() -> Iterator[None]:
    from pandas.errors import Pandas4Warning
    from scipy.stats import ConstantInputWarning

    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore", category=Pandas4Warning, module=r"alphalens\."
        )
        warnings.filterwarnings(
            "ignore", message="Factor dates do not conform", category=UserWarning
        )
        warnings.filterwarnings("ignore", category=ConstantInputWarning)
        warnings.filterwarnings("ignore", category=RuntimeWarning)
        yield


def _clean(factor: pd.Series, opens: pd.DataFrame, n: int) -> pd.DataFrame | None:
    from alphalens import utils
    from alphalens.utils import MaxLossExceededError

    buf = io.StringIO()
    try:
        # alphalens forward-fills prices, so a missing open reuses the previous one
        with _quiet_alphalens(), contextlib.redirect_stdout(buf):
            clean = utils.get_clean_factor_and_forward_returns(
                factor,
                opens,
                periods=(n,),
                quantiles=None,  # pyright: ignore[reportArgumentType]
                bins=_BINS,
                max_loss=1.0,
            )
    except MaxLossExceededError as exc:
        logger.debug("alphalens gave no data for %dD: %s", n, exc)
        return None
    except ValueError as exc:
        level = (
            logging.DEBUG if "Not enough price data" in str(exc) else logging.WARNING
        )
        logger.log(level, "alphalens gave no data for %dD: %s", n, exc)
        return None
    finally:
        if buf.getvalue():
            logger.debug("alphalens: %s", buf.getvalue().strip())
    return clean


def _mean_ic(dense: pd.DataFrame, column: str) -> float | None:
    from alphalens import performance

    if dense.empty:
        return None
    with _quiet_alphalens():
        ic = performance.factor_information_coefficient(dense)
    value = float(ic[column].mean(skipna=True))  # pyright: ignore[reportArgumentType]
    return None if math.isnan(value) else value


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _stats(n: int, rows: list[_Row], ic: float | None, min_sample: int) -> HorizonStats:
    directional = [r for r in rows if r.signal != 0]
    hits = sum(
        1
        for r in directional
        if _sign(r.signal) == _sign(r.ret if r.rel is None else r.rel)
    )
    bull = _mean([r.rel for r in directional if r.signal > 0 and r.rel is not None])
    bear = _mean([r.rel for r in directional if r.signal < 0 and r.rel is not None])
    interval = wilson(hits, len(directional))
    return HorizonStats(
        horizon_days=n,
        matured=len(rows),
        directional=len(directional),
        hits=hits,
        hit_rate=hits / len(directional) if directional else None,
        mean_bull_rel=bull,
        mean_bear_rel=bear,
        spread=bull - bear if bull is not None and bear is not None else None,
        ic=ic,
        enough=len(directional) >= min_sample,
        hit_low=interval[0] if interval else None,
        hit_high=interval[1] if interval else None,
    )
