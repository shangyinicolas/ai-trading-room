import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, FixedClock
from core.domain import Rating, Side
from core.settings import UniverseSettings, load_example_settings
from mcp_servers.data.breadth_source import BreadthScore
from mcp_servers.data.models import Bars, QuoteSnapshot, Unavailable
from meeting.broker_gateway import AccountInfo, PositionInfo
from meeting.config import ReflectionConfig
from meeting.store import (
    MeetingRecord,
    MeetingStatus,
    MeetingStore,
    QueuedOrder,
    QueuedOrderStatus,
)
from notify.models import Notice, NoticeKind
from reflection.coach import ReflectionUnavailable
from scheduler.service import Scheduler
from scheduler.settings import SchedulerSettings
from tests.meeting.harness import CONFIG_DIR
from tests.universe.test_seed import _bars, _closes
from universe.consideration import current_list

SETTINGS = load_example_settings(SchedulerSettings, "scheduler", CONFIG_DIR)
UNIVERSE = UniverseSettings.model_validate(
    {
        "stocks": {s: {"sector": "XLK"} for s in ("AAPL", "MSFT", "NVDA")},
        "etfs": {"SPY": {"group": "index"}, "XLK": {"group": "sector"}},
        "inverse_etfs": {"SH": "SPY"},
    }
)
DAY = date(2026, 11, 18)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime.combine(DAY, time(hour, minute), tzinfo=NEW_YORK)


class FakeRunner:
    def __init__(self, store: MeetingStore, clock: FixedClock) -> None:
        self.store = store
        self.clock = clock
        self.started: list[tuple[str, tuple[str, ...], str]] = []

    async def start(self, kind: str, symbols: list[str], trigger: str) -> str:
        meeting_id = f"m-{len(self.started) + 1}"
        self.started.append((kind, tuple(symbols), trigger))
        await self.store.create_meeting(
            MeetingRecord(
                meeting_id=meeting_id,
                kind=kind,
                trigger=trigger,
                symbols=tuple(symbols),
                status=MeetingStatus.RUNNING,
                started_at=self.clock.now(),
                ended_at=None,
            )
        )
        return meeting_id


@dataclass
class FakeReadonly:
    held: dict[str, Decimal] = field(default_factory=dict[str, Decimal])
    fail: bool = False

    async def get_account(self) -> AccountInfo:
        if self.fail:
            raise ConnectionError("broker down")
        positions = tuple(
            PositionInfo(
                symbol=symbol,
                qty=Decimal(1),
                avg_cost_usd=Decimal(100),
                price_usd=Decimal(100),
                weight_pct=Decimal("0.1"),
            )
            for symbol in self.held
        )
        return AccountInfo(
            cash_usd=Decimal(500),
            equity_usd=Decimal(1000),
            effective_equity_usd=Decimal(1000),
            positions=positions,
        )


class FakeMarket:
    def __init__(self, changes: dict[str, Decimal] | None = None) -> None:
        self.changes = changes or {}

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        rising = {"XLK": 0.05, "NVDA": 0.08, "MSFT": 0.04}.get(symbol, 0.01)
        return _bars(symbol, _closes(rising))

    async def breadth(self) -> BreadthScore | Unavailable:
        return BreadthScore(
            score=55, zone="x", data_date=date(2026, 11, 17), components={}
        )

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        change = self.changes.get(symbol)
        if change is None:
            return Unavailable(reason="no quote", source="yfinance")
        return QuoteSnapshot(
            symbol=symbol,
            price_usd=Decimal(100),
            change_pct=change,
            volume=1,
            as_of=datetime(2026, 11, 18, 15, 0, tzinfo=UTC),
            source="yfinance",
        )


@dataclass
class Env:
    scheduler: Scheduler
    store: MeetingStore
    clock: FixedClock
    runner: FakeRunner
    readonly: FakeReadonly
    released: list[str]
    notices: list[Notice] = field(default_factory=list[Notice])


@asynccontextmanager
async def _env(
    tmp_path: Path,
    *,
    held: dict[str, Decimal] | None = None,
    changes: dict[str, Decimal] | None = None,
    settings: SchedulerSettings = SETTINGS,
    settle_as: QueuedOrderStatus = QueuedOrderStatus.SENT,
) -> AsyncIterator[Env]:
    store = await MeetingStore.open(tmp_path / "meetings.db")
    clock = FixedClock(_at(8, 31))
    runner = FakeRunner(store, clock)
    readonly = FakeReadonly(held=held or {})
    released: list[str] = []

    notices: list[Notice] = []

    class Collect:
        async def send(self, notice: Notice) -> bool:
            notices.append(notice)
            return True

    async def release(meeting_id: str, _wait: bool) -> int:
        released.append(meeting_id)
        for queued in await store.queued_orders(meeting_id):
            await store.set_queued_order_status(queued.queue_id, settle_as)
        return 1

    scheduler = Scheduler(
        settings=settings,
        runner=runner,
        store=store,
        readonly=readonly,
        market=FakeMarket(changes),
        universe=UNIVERSE,
        calendar=TradingCalendar(),
        clock=clock,
        release_orders=release,
        notifier=Collect(),
    )
    try:
        yield Env(scheduler, store, clock, runner, readonly, released, notices)
    finally:
        await store.close()


async def _spend(store: MeetingStore, usd: str, at: datetime) -> None:
    await store.record_llm_usage(
        meeting_id="earlier",
        role_id="r",
        model="x",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cost_usd=Decimal(usd),
        cost_aud=Decimal(usd),
        at=at,
    )


async def _queue(env: Env, meeting_id: str, symbol: str) -> None:
    await env.store.add_queued_order(
        QueuedOrder(
            queue_id=f"{meeting_id}:{symbol}",
            meeting_id=meeting_id,
            decision_id=f"{meeting_id}:{symbol}",
            symbol=symbol,
            side=Side.BUY,
            qty=Decimal(1),
            limit_price_usd=Decimal(100),
            rating=Rating.BUY,
            status=QueuedOrderStatus.QUEUED,
            created_at=env.clock.now(),
        )
    )


async def _manual_meeting(env: Env, meeting_id: str, status: MeetingStatus) -> None:
    await env.store.create_meeting(
        MeetingRecord(
            meeting_id=meeting_id,
            kind="premarket",
            trigger="manual",
            symbols=(),
            status=status,
            started_at=env.clock.now(),
            ended_at=None,
        )
    )


async def test_premarket_seeds_once_then_starts_with_empty_symbols(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()
        await env.scheduler.tick()
        run = await env.store.job("premarket:2026-11-18")
        listed = [e.symbol for e in current_list(await env.store.list_changes())]
    assert env.runner.started == [("premarket", (), "schedule:premarket:2026-11-18")]
    assert run is not None
    assert (run.status, run.meeting_id) == ("started", "m-1")
    assert listed[:3] == ["SPY", "XLK", "NVDA"]


async def test_existing_list_is_not_regenerated(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        await env.store.seed_list([("QQQ", "mine")], _at(8, 0))
        await env.scheduler.tick()
        listed = [e.symbol for e in current_list(await env.store.list_changes())]
    assert listed == ["QQQ"]


async def test_release_sends_queued_orders_of_every_premarket_meeting(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()  # scheduled meeting m-1
        await _queue(env, "m-1", "NVDA")
        env.clock.set(_at(8, 50))
        await _manual_meeting(env, "m-manual", MeetingStatus.FINISHED)
        await _queue(env, "m-manual", "SPY")
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        env.clock.set(_at(9, 31))
        await env.scheduler.tick()
        run = await env.store.job("release:2026-11-18")
    assert env.released == ["m-1", "m-manual"]
    assert run is not None
    assert run.status == "done"


async def test_release_waits_for_any_running_meeting_with_a_queue(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        await _manual_meeting(env, "m-manual", MeetingStatus.RUNNING)
        await _queue(env, "m-manual", "SPY")
        env.clock.set(_at(9, 31))
        await env.scheduler.tick()
        assert env.released == []
        await env.store.set_meeting_status(
            "m-manual", MeetingStatus.FINISHED, _at(9, 32)
        )
        await env.scheduler.tick()
    assert env.released == ["m-manual"]


async def test_release_retries_while_a_quote_is_stale(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()
        await _queue(env, "m-1", "NVDA")
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        waits: list[bool] = []

        async def release(meeting_id: str, wait: bool) -> int:
            waits.append(wait)
            if wait:
                return 0  # no fresh quote: the order stays queued
            for queued in await env.store.queued_orders(meeting_id):
                await env.store.set_queued_order_status(
                    queued.queue_id, QueuedOrderStatus.REJECTED
                )
            return 1

        env.scheduler.release_orders = release
        for minute in (30, 31, 44):
            env.clock.set(_at(9, minute))
            await env.scheduler.tick()
            assert await env.store.job("release:2026-11-18") is None
        env.clock.set(_at(9, 45))
        await env.scheduler.tick()
        run = await env.store.job("release:2026-11-18")
        await env.scheduler.tick()
    assert waits == [True, True, True, False]
    assert run is not None
    assert run.status == "done"


async def test_missed_release_cancels_every_queue(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()
        await _queue(env, "m-1", "NVDA")
        await _manual_meeting(env, "m-manual", MeetingStatus.FINISHED)
        await _queue(env, "m-manual", "SPY")
        env.clock.set(_at(16, 5))
        await env.scheduler.tick()
        orders = [
            *await env.store.queued_orders("m-1"),
            *await env.store.queued_orders("m-manual"),
        ]
    assert {o.status for o in orders} == {QueuedOrderStatus.CANCELLED}
    assert env.released == []


async def test_missed_premarket_is_recorded_not_run(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        env.clock.set(_at(9, 45))
        await env.scheduler.tick()
        run = await env.store.job("premarket:2026-11-18")
    assert env.runner.started == []
    assert run is not None
    assert run.status == "missed"


async def test_failed_premarket_is_retried_in_its_window(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        real_start = env.runner.start

        async def broken(kind: str, symbols: list[str], trigger: str) -> str:
            raise ConnectionError("backend busy")

        env.runner.start = broken  # type: ignore[method-assign]
        await env.scheduler.tick()
        assert await env.store.job("premarket:2026-11-18") is None
        env.runner.start = real_start  # type: ignore[method-assign]
        await env.scheduler.tick()
    assert len(env.runner.started) == 1


async def test_release_waits_for_running_premarket(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        await env.scheduler.tick()
        await _queue(env, "m-1", "NVDA")
        env.clock.set(_at(9, 31))
        await env.scheduler.tick()
        assert env.released == []
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 32))
        env.clock.set(_at(9, 33))
        await env.scheduler.tick()
        await env.scheduler.tick()
        run = await env.store.job("release:2026-11-18")
    assert env.released == ["m-1"]
    assert run is not None
    assert run.status == "done"


async def test_release_without_premarket_meeting_has_nothing_to_send(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        env.clock.set(_at(9, 45))
        await env.scheduler.tick()
        run = await env.store.job("release:2026-11-18")
    assert env.released == []
    assert run is not None
    assert run.status == "nothing"


async def test_big_move_starts_one_lite_meeting_per_day(tmp_path: Path) -> None:
    async with _env(
        tmp_path,
        held={"AAPL": Decimal(1), "MSFT": Decimal(1)},
        changes={"AAPL": Decimal("-0.031"), "MSFT": Decimal("0.01")},
    ) as env:
        env.clock.set(_at(7, 0))
        await env.scheduler.tick()
        assert env.runner.started == []  # before the open the change is stale
        await env.store.claim_job("premarket:2026-11-18", DAY, _at(8, 30))
        await env.store.finish_job("premarket:2026-11-18", "skipped")
        env.clock.set(_at(10, 0))
        await env.scheduler.tick()
        await env.scheduler.tick()
    assert env.runner.started == [("lite", ("AAPL",), "schedule:move:2026-11-18:AAPL")]


async def test_budget_reached_skips_meetings_but_releases_orders(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path, held={"AAPL": Decimal(1)}) as env:
        await env.scheduler.tick()  # pre-market meeting m-1 starts within budget
        await _queue(env, "m-1", "AAPL")
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        await _spend(env.store, str(SETTINGS.daily_budget_usd), _at(9, 1))
        env.clock.set(_at(9, 31))
        env.scheduler.market = FakeMarket({"AAPL": Decimal("0.05")})
        await env.scheduler.tick()
        move = await env.store.job("move:2026-11-18:AAPL")
    assert env.released == ["m-1"]
    assert len(env.runner.started) == 1
    assert move is not None
    assert move.status == "skipped"
    assert move.reason is not None
    assert "budget" in move.reason


async def test_monthly_budget_counts_earlier_days(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        await _spend(
            env.store, str(SETTINGS.monthly_budget_usd), _at(8, 0).replace(day=2)
        )
        await env.scheduler.tick()
        run = await env.store.job("premarket:2026-11-18")
    assert env.runner.started == []
    assert run is not None
    assert run.status == "skipped"


async def test_failing_job_does_not_stop_other_jobs(tmp_path: Path) -> None:
    async with _env(tmp_path, held={"AAPL": Decimal(1)}) as env:
        await env.scheduler.tick()
        await _queue(env, "m-1", "AAPL")
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        env.clock.set(_at(9, 31))

        async def broken(meeting_id: str, _wait: bool) -> int:
            raise RuntimeError("trading gateway down")

        env.scheduler.release_orders = broken
        env.scheduler.market = FakeMarket({"AAPL": Decimal("0.05")})
        await env.scheduler.tick()
    assert [kind for kind, _, _ in env.runner.started] == ["premarket", "lite"]


class _Cancelled(FakeMarket):
    async def breadth(self) -> BreadthScore | Unavailable:
        raise asyncio.CancelledError


async def test_shutdown_while_generating_the_list_gives_back_claim(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        env.scheduler.market = _Cancelled()
        with pytest.raises(asyncio.CancelledError):
            await env.scheduler.tick()
        assert await env.store.job("premarket:2026-11-18") is None


async def test_failed_meeting_start_gives_back_claim(tmp_path: Path) -> None:
    async with _env(tmp_path, held={"AAPL": Decimal(1)}) as env:

        async def broken(kind: str, symbols: list[str], trigger: str) -> str:
            raise KeyError(kind)

        env.runner.start = broken  # type: ignore[method-assign]
        await env.scheduler.tick()
        assert await env.store.job("premarket:2026-11-18") is None


async def test_stale_running_claim_is_retried(tmp_path: Path) -> None:
    async with _env(tmp_path, held={"AAPL": Decimal(1)}) as env:
        await env.store.claim_job("premarket:2026-11-18", DAY, _at(8, 31))
        env.clock.set(_at(8, 35))
        await env.scheduler.tick()
        assert env.runner.started == []
        env.clock.set(_at(8, 45))
        await env.scheduler.tick()
    assert len(env.runner.started) == 1


async def test_missed_release_cancels_queued_orders(tmp_path: Path) -> None:
    async with _env(tmp_path, held={"AAPL": Decimal(1)}) as env:
        await env.scheduler.tick()
        await env.store.add_queued_order(
            QueuedOrder(
                queue_id="q-1",
                meeting_id="m-1",
                decision_id="m-1:AAPL",
                symbol="AAPL",
                side=Side.BUY,
                qty=Decimal(1),
                limit_price_usd=Decimal(100),
                rating=Rating.BUY,
                status=QueuedOrderStatus.QUEUED,
                created_at=_at(8, 40),
            )
        )
        env.clock.set(_at(16, 5))
        await env.scheduler.tick()
        (order,) = await env.store.queued_orders("m-1")
        run = await env.store.job("release:2026-11-18")
    assert order.status is QueuedOrderStatus.CANCELLED
    assert run is not None
    assert run.status == "missed"
    assert env.released == []


async def test_move_check_survives_one_failing_start(tmp_path: Path) -> None:
    async with _env(
        tmp_path,
        held={"AAPL": Decimal(1), "MSFT": Decimal(1)},
        changes={"AAPL": Decimal("0.05"), "MSFT": Decimal("0.05")},
    ) as env:
        real_start = env.runner.start

        async def flaky(kind: str, symbols: list[str], trigger: str) -> str:
            if symbols == ["AAPL"]:
                raise RuntimeError("boom")
            return await real_start(kind, symbols, trigger)

        env.runner.start = flaky  # type: ignore[method-assign]
        env.clock.set(_at(10, 0))
        await env.store.claim_job("premarket:2026-11-18", DAY, _at(8, 30))
        await env.store.finish_job("premarket:2026-11-18", "skipped")
        await env.scheduler.tick()
        aapl = await env.store.job("move:2026-11-18:AAPL")
    assert env.runner.started == [("lite", ("MSFT",), "schedule:move:2026-11-18:MSFT")]
    assert aapl is None


class _Inbox:
    def __init__(self) -> None:
        self.notices: list[Notice] = []

    async def send(self, notice: Notice) -> bool:
        self.notices.append(notice)
        return True


async def test_budget_skip_is_notified_once_a_day(tmp_path: Path) -> None:
    inbox = _Inbox()
    async with _env(
        tmp_path,
        held={"AAPL": Decimal(1), "MSFT": Decimal(1)},
        changes={"AAPL": Decimal("0.05"), "MSFT": Decimal("0.05")},
    ) as env:
        env.scheduler.notifier = inbox
        await _spend(env.store, str(SETTINGS.daily_budget_usd), _at(8, 0))
        await env.scheduler.tick()  # pre-market skipped
        env.clock.set(_at(10, 0))
        await env.scheduler.tick()  # two lite meetings skipped
        env.clock.set(_at(16, 5))
        await env.scheduler.tick()  # release missed, nothing was queued
    assert [n.kind for n in inbox.notices] == [NoticeKind.BUDGET]


async def test_missed_premarket_is_notified(tmp_path: Path) -> None:
    inbox = _Inbox()
    async with _env(tmp_path) as env:
        env.scheduler.notifier = inbox
        env.clock.set(_at(9, 45))
        await env.scheduler.tick()
        await env.scheduler.tick()
    assert [n.kind for n in inbox.notices] == [NoticeKind.MISSED]


class FakeReflector:
    def __init__(
        self, config: ReflectionConfig, *, error: Exception | None = None
    ) -> None:
        self.config = config
        self.error = error
        self.started: list[str] = []

    async def start(self, trigger: str) -> int:
        if self.error is not None:
            raise self.error
        self.started.append(trigger)
        return len(self.started)


def _with_reflector(env: Env, reflector: FakeReflector) -> None:
    env.scheduler.reflector = reflector


async def test_reflection_runs_once(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        reflector = FakeReflector(ReflectionConfig(weekday=DAY.weekday()))
        _with_reflector(env, reflector)
        env.clock.set(_at(16, 31))
        await env.scheduler.tick()
        await env.scheduler.tick()
        assert reflector.started == [f"schedule:reflection:{DAY.isoformat()}"]
        run = await env.store.job(f"reflection:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "started"


async def test_reflection_runs_in_headroom_above_daily_budget(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        reflector = FakeReflector(ReflectionConfig(weekday=DAY.weekday()))
        _with_reflector(env, reflector)
        spent = SETTINGS.daily_budget_usd + SETTINGS.reflection_budget_usd / 2
        await _spend(env.store, str(spent), _at(9, 0))
        env.clock.set(_at(16, 31))
        await env.scheduler.tick()
        assert reflector.started == [f"schedule:reflection:{DAY.isoformat()}"]


async def test_reflection_skipped_over_budget(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        reflector = FakeReflector(ReflectionConfig(weekday=DAY.weekday()))
        _with_reflector(env, reflector)
        spent = SETTINGS.daily_budget_usd + SETTINGS.reflection_budget_usd
        await _spend(env.store, str(spent), _at(9, 0))
        env.clock.set(_at(16, 31))
        await env.scheduler.tick()
        assert reflector.started == []
        run = await env.store.job(f"reflection:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "skipped"


async def test_reflection_unavailable_is_skipped(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        reflector = FakeReflector(
            ReflectionConfig(weekday=DAY.weekday()),
            error=ReflectionUnavailable("no coach role"),
        )
        _with_reflector(env, reflector)
        env.clock.set(_at(16, 31))
        await env.scheduler.tick()
        run = await env.store.job(f"reflection:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "skipped"
        assert run.reason == "no coach role"


@pytest.mark.parametrize(
    "settled", [QueuedOrderStatus.FAILED, QueuedOrderStatus.UNCERTAIN]
)
async def test_release_pushes_failed_and_uncertain(
    tmp_path: Path, settled: QueuedOrderStatus
) -> None:
    async with _env(tmp_path, settle_as=settled) as env:
        await env.scheduler.tick()  # scheduled meeting m-1
        await _queue(env, "m-1", "NVDA")
        await env.store.set_meeting_status("m-1", MeetingStatus.FINISHED, _at(9, 0))
        env.clock.set(_at(9, 31))
        await env.scheduler.tick()
    (notice,) = [n for n in env.notices if n.kind is NoticeKind.REJECTED]
    assert notice.symbol == "NVDA"
    assert settled.value in notice.title
    text = f"{notice.title} {notice.detail}"
    assert not any(ch.isdigit() for ch in text)


class FakeTrackRecord:
    def __init__(
        self, *, result: object | None = object(), error: Exception | None = None
    ) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    async def refresh(self) -> object | None:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


async def test_track_record_job_runs_once(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        track_record = FakeTrackRecord()
        env.scheduler.track_record = track_record
        env.clock.set(_at(17, 5))
        await env.scheduler.tick()
        await env.scheduler.tick()
        assert track_record.calls == 1
        run = await env.store.job(f"track-record:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "done"


async def test_track_record_without_result_is_skipped(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        env.scheduler.track_record = FakeTrackRecord(result=None)
        env.clock.set(_at(17, 5))
        await env.scheduler.tick()
        run = await env.store.job(f"track-record:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "skipped"


async def test_track_record_failure_is_recorded_not_retried(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        track_record = FakeTrackRecord(error=RuntimeError("yfinance down"))
        env.scheduler.track_record = track_record
        env.clock.set(_at(17, 5))
        await env.scheduler.tick()
        env.clock.set(_at(17, 30))
        await env.scheduler.tick()
        assert track_record.calls == 1
        run = await env.store.job(f"track-record:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "failed"
        assert run.reason == "yfinance down"


async def test_track_record_failure_without_message_names_the_type(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        env.scheduler.track_record = FakeTrackRecord(error=RuntimeError())
        env.clock.set(_at(17, 5))
        await env.scheduler.tick()
        run = await env.store.job(f"track-record:{DAY.isoformat()}")
        assert run is not None
        assert run.reason == "RuntimeError"


async def test_strategy_lab_job_runs_once_and_records_a_skip(tmp_path: Path) -> None:
    async with _env(tmp_path) as env:
        lab = FakeTrackRecord(result=None)
        env.scheduler.strategy_lab = lab
        env.clock.set(_at(17, 15))
        await env.scheduler.tick()
        await env.scheduler.tick()
        assert lab.calls == 1
        run = await env.store.job(f"strategy-lab:{DAY.isoformat()}")
        assert run is not None
        assert run.status == "skipped"


async def test_strategy_lab_failure_does_not_stop_the_track_record(
    tmp_path: Path,
) -> None:
    async with _env(tmp_path) as env:
        env.scheduler.track_record = track_record = FakeTrackRecord()
        env.scheduler.strategy_lab = FakeTrackRecord(error=RuntimeError("no bars"))
        env.clock.set(_at(17, 15))
        await env.scheduler.tick()
        assert track_record.calls == 1
        run = await env.store.job(f"strategy-lab:{DAY.isoformat()}")
        assert run is not None
        assert (run.status, run.reason) == ("failed", "no bars")
