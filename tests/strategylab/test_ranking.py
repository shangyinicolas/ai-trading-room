from datetime import date

import pytest

from strategylab.models import SourceInfo, Status, StrategyInfo, WindowStats
from strategylab.ranking import Thresholds, rank, status_of

LIMITS = Thresholds(min_live_days=40, min_entries=20, demote_hit_rate=0.45)


def stats(
    *,
    days: int = 60,
    matured: int = 25,
    hit_rate: float | None = 0.55,
    total: float | None = 0.05,
    pool: float | None = 0.03,
    score: float | None = 1.0,
) -> WindowStats:
    return WindowStats(
        start=date(2026, 1, 2) if days else None,
        end=date(2026, 3, 31) if days else None,
        days=days,
        total_return=total,
        pool_return=pool,
        spy_return=0.02,
        max_drawdown=0.05,
        avg_exposure=0.5,
        entries=matured,
        matured=matured,
        hits=0,
        hit_rate=hit_rate,
        score=score,
    )


def info(strategy_id: str) -> StrategyInfo:
    return StrategyInfo(
        id=strategy_id,
        name=strategy_id,
        style="trend",  # pyright: ignore[reportArgumentType]
        params={},
        live_since=date(2026, 12, 22),
        summary="s",
        source=SourceInfo(title="t", author="a", url="u"),
        differs="d",
    )


@pytest.mark.parametrize(
    ("live", "expected"),
    [
        (stats(days=39), Status.TRIAL),
        (stats(matured=19), Status.TRIAL),
        (stats(days=40, matured=20), Status.ACTIVE),
        (stats(hit_rate=0.45), Status.ACTIVE),
        (stats(hit_rate=0.449), Status.DEMOTED),
        (stats(total=-0.01, pool=0.02), Status.DEMOTED),
        (stats(total=-0.01, pool=-0.02), Status.ACTIVE),
    ],
)
def test_status(live: WindowStats, expected: Status) -> None:
    assert status_of(live, LIMITS) is expected


def test_active_then_trial_then_demoted() -> None:
    empty = stats(days=0, matured=0, hit_rate=None, total=None, score=None)
    records = rank(
        [
            (info("trial_good"), stats(score=9.0), empty),
            (info("demoted"), stats(score=5.0), stats(hit_rate=0.3, score=8.0)),
            (info("active_low"), stats(score=0.0), stats(score=0.5)),
            (info("active_high"), stats(score=0.0), stats(score=2.0)),
            (info("trial_none"), stats(score=None), empty),
        ],
        LIMITS,
    )
    assert [(r.info.id, r.rank, r.ranked_on) for r in records] == [
        ("active_high", 1, "live"),
        ("active_low", 2, "live"),
        ("trial_good", 3, "backtest"),
        ("trial_none", 4, "backtest"),
        ("demoted", 5, "live"),
    ]
