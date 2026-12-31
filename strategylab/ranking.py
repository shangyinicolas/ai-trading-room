"""Trial, active or demoted, and the order the library is shown in."""

from collections.abc import Sequence
from dataclasses import dataclass

from strategylab.models import (
    Status,
    StrategyInfo,
    StrategyRecord,
    WindowStats,
)


@dataclass(frozen=True)
class Thresholds:
    min_live_days: int = 40
    min_entries: int = 20
    """Matured live entries needed, the track record's minimum sample."""
    demote_hit_rate: float = 0.45


def status_of(live: WindowStats, limits: Thresholds) -> Status:
    if live.days < limits.min_live_days or live.matured < limits.min_entries:
        return Status.TRIAL
    hit_rate = live.hit_rate if live.hit_rate is not None else 0.0
    lost_in_a_rising_pool = (
        live.total_return is not None
        and live.total_return < 0
        and live.pool_return is not None
        and live.pool_return > 0
    )
    if hit_rate < limits.demote_hit_rate or lost_in_a_rising_pool:
        return Status.DEMOTED
    return Status.ACTIVE


_GROUP = {Status.ACTIVE: 0, Status.TRIAL: 1, Status.DEMOTED: 2}


def rank(
    results: Sequence[tuple[StrategyInfo, WindowStats, WindowStats]],
    limits: Thresholds,
) -> list[StrategyRecord]:
    """Active by live score, then trial by backtest score, then demoted by
    live score; a missing score sorts last in its group."""
    rows = []
    for info, backtest, live in results:
        status = status_of(live, limits)
        on_live = status is not Status.TRIAL
        score = (live if on_live else backtest).score
        rows.append((status, on_live, score, info, backtest, live))
    rows.sort(
        key=lambda r: (
            _GROUP[r[0]],
            r[2] is None,
            -(r[2] or 0.0),
            r[3].id,
        )
    )
    return [
        StrategyRecord(
            info=info,
            status=status,
            rank=n,
            ranked_on="live" if on_live else "backtest",
            backtest=backtest,
            live=live,
        )
        for n, (status, on_live, _, info, backtest, live) in enumerate(rows, start=1)
    ]
