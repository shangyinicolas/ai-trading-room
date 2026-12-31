"""The monitor end to end with fakes: source, hub, triage, waker, billing."""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from core.calendar import TradingCalendar
from core.settings import load_example_settings
from meeting.costs import PricingConfig
from meeting.fake_llm import FakeLlm
from meeting.llm import Usage
from meeting.store import MeetingStore
from newswatch.billing import TRIAGE_ROLE, SharedBudget, StoreBilling
from newswatch.briefing import Briefing
from newswatch.earnings import EarningsClassifier
from newswatch.hub import NewsHub
from newswatch.models import AlertAction, Category, Direction, Scope, Urgency
from newswatch.rules import RuleFilter, WatchSets
from newswatch.service import CachedWatch, NewsWatch
from newswatch.settings import NewsWatchSettings
from newswatch.sources.base import NewsSource
from newswatch.sources.fake import FakeReplaySource
from newswatch.store import NewsStore
from newswatch.triage import ItemRating, Triage, TriageResult
from newswatch.waker import Waker
from scheduler.settings import SchedulerSettings
from tests.newswatch.helpers import NOW, clock, make_item
from tests.newswatch.test_waker import Checker, Sender, Starter

CONFIG = Path(__file__).resolve().parents[2] / "config"
WATCH = WatchSets(holdings=frozenset({"ACME"}), benchmarks=frozenset({"SPY"}))


async def _watch() -> WatchSets:
    return WATCH


class Rig:
    def __init__(
        self,
        monitor: NewsWatch,
        store: NewsStore,
        meeting_store: MeetingStore,
        sender: Sender,
        starter: Starter,
        checker: Checker,
        briefing: Briefing,
    ) -> None:
        self.briefing = briefing
        self.monitor = monitor
        self.store = store
        self.meeting_store = meeting_store
        self.sender = sender
        self.starter = starter
        self.checker = checker


@asynccontextmanager
async def rig(
    tmp_path: Path,
    sources: Sequence[NewsSource],
    llm: FakeLlm | None,
    *,
    shared: SchedulerSettings | None = None,
    **settings: object,
) -> AsyncIterator[Rig]:
    path = tmp_path / "meetings.db"
    news = await NewsStore.open(path)
    meetings = await MeetingStore.open(path)
    fake_clock = clock()
    config = NewsWatchSettings.model_validate(
        {"triage": {"batch_wait_s": 0}, **settings}
    )
    pricing = load_example_settings(PricingConfig, "pricing", CONFIG)
    billing = StoreBilling(
        meetings, pricing, fake_clock, lambda: shared, config.triage.daily_budget_usd
    )
    rules = RuleFilter(config.filter)
    cached = CachedWatch(_watch, fake_clock)
    triage = Triage(
        llm=llm,
        model="claude-haiku-5-5",
        settings=config.triage,
        prompt="PROMPT",
        book=billing,
        budget=billing,
        rules=rules,
        clock=fake_clock,
    )
    sender, checker, starter = Sender(), Checker(), Starter()
    briefing = Briefing(
        news,
        config.briefing,
        fake_clock,
        same_story_similarity=config.waker.same_story_similarity,
    )
    waker = Waker(
        settings=config.waker,
        store=news,
        clock=fake_clock,
        calendar=TradingCalendar(),
        watch=cached,
        budget=SharedBudget(billing),
        notifier=sender,
        checker=checker,
        starter=starter,
        meeting_kinds=lambda: ("news",),
        briefing=briefing,
    )
    hub = NewsHub(
        news, config, fake_clock, cached, EarningsClassifier(config.earnings), rules
    )
    monitor = NewsWatch(
        settings=config,
        sources=sources,
        off=[],
        hub=hub,
        triage=triage,
        waker=waker,
        store=news,
        watch=cached,
        clock=fake_clock,
        briefing=briefing,
    )
    try:
        yield Rig(monitor, news, meetings, sender, starter, checker, briefing)
    finally:
        await monitor.close()
        await news.close()
        await meetings.close()


FED_ITEM = make_item(
    "FOMC raises the federal funds rate by 50 basis points",
    item_id="fed:1",
    source="fed",
    category=Category.MACRO,
    symbols=(),
    official=True,
)


async def _until(predicate, limit: float = 5.0) -> None:
    async with asyncio.timeout(limit):
        while not await predicate():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_an_official_rate_decision_wakes_the_room_even_without_a_model(
    tmp_path: Path,
) -> None:
    source = FakeReplaySource([FED_ITEM], clock(), name="fed", hold=True)
    async with rig(tmp_path, [source], llm=None) as r:
        r.monitor.start()

        async def started() -> bool:
            return bool(r.starter.started)

        await _until(started)
        assert r.starter.started == [("news", ["ACME"], "news:fed:1")]
        (stored,) = await r.store.items()
        assert stored.verdict is not None
        assert stored.verdict.origin == "rule"
        assert stored.verdict.score == 8
        assert r.monitor.stats.rated_by_rules == 1

        async def counted() -> bool:
            return r.monitor.stats.alerts == 1

        await _until(counted)


async def test_model_ratings_are_stored_booked_and_cost_counts(tmp_path: Path) -> None:
    items = [
        make_item("Acme Widgets recalls its flagship product line", item_id="a:1"),
        make_item("Acme Widgets opens a small office", item_id="a:2"),
    ]
    llm = FakeLlm(
        script={
            TRIAGE_ROLE: [
                TriageResult(
                    ratings=[
                        ItemRating(
                            ref="n1",
                            score=9,
                            scope=Scope.SYMBOL,
                            direction=Direction.BEARISH,
                            urgency=Urgency.NOW,
                            affected_symbols=["ACME"],
                            reason="Recall of the main product.",
                        ),
                        ItemRating(
                            ref="n2",
                            score=2,
                            scope=Scope.SYMBOL,
                            direction=Direction.NEUTRAL,
                            urgency=Urgency.WATCH,
                        ),
                    ]
                )
            ]
        }
    )
    source = FakeReplaySource([], clock(), name="alpaca", hold=True)
    async with rig(tmp_path, [source], llm) as r:
        await r.monitor.on_items(items)
        r.monitor.start()

        async def done() -> bool:
            return r.monitor.stats.rated_by_model == 2

        await _until(done)
        by_id = {s.item.item_id: s for s in await r.store.items()}
        assert by_id["a:1"].verdict is not None
        assert by_id["a:1"].verdict.score == 9
        assert by_id["a:2"].verdict is not None
        assert by_id["a:2"].verdict.score == 2
        assert len(r.starter.started) == 1
        assert r.starter.started[0][2] == "news:a:1"
        assert await r.meeting_store.llm_usage_count("news-triage") == 1
        spent = await r.meeting_store.llm_cost_by_role_since(NOW - timedelta(days=1))
        assert spent[TRIAGE_ROLE] > Decimal(0)


async def test_irrelevant_items_never_reach_the_model(tmp_path: Path) -> None:
    llm = FakeLlm()
    source = FakeReplaySource(
        [make_item("Zeta Corp changes its logo", symbols=("ZETA",))],
        clock(),
        hold=True,
    )
    async with rig(tmp_path, [source], llm) as r:
        r.monitor.start()

        async def seen() -> bool:
            return r.monitor.stats.received == 1

        await _until(seen)
        await asyncio.sleep(0.05)
        assert llm.calls == []
        assert r.monitor.stats.passed_filter == 0
        (stored,) = await r.store.items()
        assert stored.passed_filter is False


async def test_a_daily_triage_budget_stops_the_model_but_not_official_alerts(
    tmp_path: Path,
) -> None:
    llm = FakeLlm()
    source = FakeReplaySource([FED_ITEM], clock(), name="fed", hold=True)
    async with rig(
        tmp_path,
        [source],
        llm,
        triage={"batch_wait_s": 0, "daily_budget_usd": "0.0001"},
    ) as r:
        await r.meeting_store.record_llm_usage(
            meeting_id="news-triage",
            role_id=TRIAGE_ROLE,
            model="claude-haiku-5-5",
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cost_usd=Decimal("0.01"),
            cost_aud=Decimal("0.02"),
            at=NOW,
        )
        r.monitor.start()

        async def started() -> bool:
            return bool(r.starter.started)

        await _until(started)
        assert llm.calls == []
        (stored,) = await r.store.items()
        assert stored.verdict is not None
        assert stored.verdict.origin == "rule"


async def test_shared_daily_budget_also_stops_the_model(tmp_path: Path) -> None:
    shared = SchedulerSettings.model_validate(
        {
            "enabled": False,
            "daily_budget_usd": "0.01",
            "monthly_budget_usd": "20",
        }
    )
    llm = FakeLlm()
    source = FakeReplaySource([FED_ITEM], clock(), name="fed", hold=True)
    async with rig(tmp_path, [source], llm, shared=shared) as r:
        await r.meeting_store.record_llm_usage(
            meeting_id="some-meeting",
            role_id="trader",
            model="claude-sonnet-5-5",
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cost_usd=Decimal("0.05"),
            cost_aud=Decimal("0.08"),
            at=NOW,
        )
        r.monitor.start()

        async def alerted() -> bool:
            return r.monitor.stats.alerts == 1

        await _until(alerted)
        assert llm.calls == []
        # The meeting itself is also refused by the same budget.
        assert r.starter.started == []
        assert len(r.sender.notices) == 1


async def test_a_crashing_source_does_not_stop_a_healthy_one(tmp_path: Path) -> None:
    bad = FakeReplaySource([make_item()], clock(), name="bad", fail_after=0)
    good = FakeReplaySource([FED_ITEM], clock(), name="fed", hold=True)
    async with rig(tmp_path, [bad, good], llm=None) as r:
        r.monitor.start()

        async def started() -> bool:
            return bool(r.starter.started)

        await _until(started)
        states = {h.name: h.state for h in r.monitor.health()}
        assert states["fed"] == "ok"
        assert states["bad"] in {"degraded", "down"}


async def test_process_never_raises_when_the_store_fails(tmp_path: Path) -> None:
    source = FakeReplaySource([], clock(), hold=True)
    async with rig(tmp_path, [source], llm=None) as r:
        candidates = await r.monitor._hub.ingest([FED_ITEM])  # pyright: ignore[reportPrivateUsage]
        await r.store.close()
        alerts = await r.monitor.process(candidates)
        assert alerts == []


async def test_cached_watch_reads_the_broker_once_a_minute_and_survives_errors() -> (
    None
):
    calls = 0
    fail = False
    fake_clock = clock()

    async def inner() -> WatchSets:
        nonlocal calls
        calls += 1
        if fail:
            raise RuntimeError("broker down")
        return WATCH

    cached = CachedWatch(inner, fake_clock)
    assert await cached() == WATCH
    assert await cached() == WATCH
    assert calls == 1
    fake_clock.advance(61)
    fail = True
    assert await cached() == WATCH  # keeps the last good sets
    assert calls == 2


async def test_cached_watch_without_any_good_read_is_empty() -> None:
    async def inner() -> WatchSets:
        raise RuntimeError("broker down")

    assert await CachedWatch(inner, clock())() == WatchSets()


async def test_billing_books_usage_under_the_pseudo_meeting(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        pricing = load_example_settings(PricingConfig, "pricing", CONFIG)
        billing = StoreBilling(store, pricing, clock(), lambda: None, Decimal("1"))
        await billing.record(
            Usage(
                model="claude-haiku-5-5",
                input_tokens=1_000_000,
                output_tokens=0,
                cache_read_tokens=0,
            )
        )
        usd, _ = await store.llm_cost_totals("news-triage")
        assert usd == Decimal("0.10")
        assert await billing.refusal() is None
        await billing.record(
            Usage(
                model="unknown-model",
                input_tokens=5,
                output_tokens=5,
                cache_read_tokens=0,
            )
        )
        assert await store.llm_usage_count("news-triage") == 2
    finally:
        await store.close()


async def test_item_alert_actions_are_stored(tmp_path: Path) -> None:
    source = FakeReplaySource([FED_ITEM], clock(), name="fed", hold=True)
    async with rig(tmp_path, [source], llm=None) as r:
        r.monitor.start()

        async def stored() -> bool:
            return bool(await r.store.alerts())

        await _until(stored)
        (alert,) = await r.store.alerts()
        assert alert.action in {AlertAction.MEETING, AlertAction.NOTIFIED}
