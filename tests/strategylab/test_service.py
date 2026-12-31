import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from core.calendar import TradingCalendar
from core.clock import FixedClock
from mcp_servers.data.models import Bars, Unavailable
from meeting.store import MeetingStore
from scheduler.settings import StrategyLabSettings
from strategylab.__main__ import strategy_lines
from strategylab.base import NY
from strategylab.models import StrategyLabSnapshot
from strategylab.service import StrategyLabService
from strategylab.strategies import STRATEGIES
from tests.strategylab.bars import random_walk, to_bars

NOW = datetime(2026, 12, 22, 22, 10, tzinfo=UTC)
LATER = datetime(2027, 4, 1, 22, 10, tzinfo=UTC)


def walk(seed: int, end: str, n: int = 700) -> pd.DataFrame:
    data = random_walk(n, seed)
    data.index = pd.bdate_range(end=end, periods=n, tz=NY)
    return data


class FakeBars:
    def __init__(self, end: str, symbols: dict[str, int]) -> None:
        self._data = {s: walk(seed, end) for s, seed in symbols.items()}
        self.days: list[int] = []
        self.requested: list[str] = []

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        self.requested.append(symbol)
        self.days.append(days)
        data = self._data.get(symbol)
        if data is None:
            return Unavailable(reason="no data", source="yfinance")
        return to_bars(symbol, data.iloc[-days:])


def service(
    store: MeetingStore,
    prices: FakeBars,
    pool: tuple[str, ...],
    now: datetime = NOW,
) -> StrategyLabService:
    return StrategyLabService(
        store,
        prices,
        pool=lambda: pool,
        settings=StrategyLabSettings,
        calendar=TradingCalendar(),
        clock=FixedClock(now),
    )


async def test_refresh_saves_a_ranked_snapshot(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    prices = FakeBars("2026-12-22", {"SPY": 1, "AAA": 2, "BBB": 3})
    snapshot = await service(store, prices, ("AAA", "BBB", "GONE")).refresh()
    assert snapshot is not None
    assert snapshot.symbols == ["AAA", "BBB"]
    assert snapshot.skipped_symbols == ["GONE"]
    assert [r.rank for r in snapshot.strategies] == list(range(1, 10))
    assert {r.info.id for r in snapshot.strategies} == {s.id for s in STRATEGIES}
    assert all(r.status == "trial" for r in snapshot.strategies)
    assert all(r.backtest.days == 250 for r in snapshot.strategies)
    assert all(r.live.days == 0 for r in snapshot.strategies)
    assert prices.days[0] == 260 + 250 + 10
    latest = await store.latest_strategy_snapshot()
    assert latest is not None
    assert latest[0] == NOW
    assert StrategyLabSnapshot.model_validate(latest[1]) == snapshot
    assert len(strategy_lines(snapshot)) == 9
    await store.close()


async def test_live_days_count_from_live_since(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    prices = FakeBars("2027-04-01", {"SPY": 1, "AAA": 2})
    snapshot = await service(store, prices, ("AAA",), now=LATER).refresh()
    assert snapshot is not None
    record = snapshot.strategies[0]
    assert record.live.start is not None
    assert record.live.start.isoformat() == "2026-12-22"
    assert record.live.days > 60
    assert prices.days[0] > 260 + 250 + 60
    await store.close()


async def test_no_spy_keeps_the_previous_snapshot(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    await store.save_strategy_snapshot(NOW, {"old": True})
    prices = FakeBars("2026-12-22", {"AAA": 2})
    with caplog.at_level("WARNING", logger="strategylab.service"):
        assert await service(store, prices, ("AAA",)).refresh() is None
    assert prices.requested == ["SPY"]
    latest = await store.latest_strategy_snapshot()
    assert latest is not None
    assert latest[1] == {"old": True}
    assert any("SPY" in r.getMessage() for r in caplog.records)
    await store.close()


async def test_spy_in_the_pool_is_fetched_once(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    prices = FakeBars("2026-12-22", {"SPY": 1})
    snapshot = await service(store, prices, ("SPY", "SPY")).refresh()
    assert snapshot is not None
    assert snapshot.symbols == ["SPY"]
    assert prices.requested == ["SPY"]
    await store.close()


async def test_store_keeps_only_the_newest_30(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    assert await store.latest_strategy_snapshot() is None
    for n in range(35):
        await store.save_strategy_snapshot(NOW + timedelta(days=n), {"n": n})
    async with store._db.execute(  # pyright: ignore[reportPrivateUsage]
        "SELECT COUNT(*) FROM strategy_snapshots"
    ) as cursor:
        row = await cursor.fetchone()
    assert row is not None
    assert row[0] == 30
    latest = await store.latest_strategy_snapshot()
    assert latest == (NOW + timedelta(days=34), {"n": 34})
    await store.close()


def test_models_import_stays_light() -> None:
    """Meetings read snapshots through strategylab.models; pandas stays out."""
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import strategylab.models, sys; print('pandas' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "False"
