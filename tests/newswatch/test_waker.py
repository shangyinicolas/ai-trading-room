"""The waker's gates: threshold, window (with DST), cap, cooldown, story, budget."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.calendar import TradingCalendar
from core.clock import FixedClock
from meeting.news_check import NewsCheckVerdict
from newswatch.briefing import Briefing
from newswatch.models import (
    AlertAction,
    Category,
    Direction,
    NewsItem,
    Scope,
    Urgency,
    Verdict,
)
from newswatch.rules import WatchSets
from newswatch.settings import BriefingSettings, WakerSettings
from newswatch.store import NewsStore
from newswatch.waker import Waker
from notify.models import Notice, NoticeKind, RichMessage
from notify.settings import NotifyPrefs
from tests.newswatch.helpers import NOW, clock, make_item

WATCH = WatchSets(
    holdings=frozenset({"ACME"}),
    listed=frozenset({"BOLT"}),
    benchmarks=frozenset({"SPY"}),
)


async def _watch() -> WatchSets:
    return WATCH


class Sender:
    def __init__(self, fail: bool = False) -> None:
        self.notices: list[Notice | RichMessage] = []
        self.fail = fail

    async def send(self, notice: Notice | RichMessage) -> bool:
        if self.fail:
            raise RuntimeError("push down")
        self.notices.append(notice)
        return True


class Checker:
    def __init__(self, escalate: bool = True, error: Exception | None = None) -> None:
        self.escalate = escalate
        self.error = error
        self.materials: list[list[str]] = []

    async def news_check(self, material: list[str]) -> NewsCheckVerdict:
        self.materials.append(material)
        if self.error is not None:
            raise self.error
        return NewsCheckVerdict(escalate=self.escalate, reason="Looks material.")


class Starter:
    def __init__(self) -> None:
        self.started: list[tuple[str, list[str], str]] = []

    async def start(self, kind: str, symbols: list[str], trigger: str) -> str:
        self.started.append((kind, symbols, trigger))
        return f"meeting{len(self.started)}"


class Budget:
    def __init__(self, reason: str | None = None) -> None:
        self.reason = reason

    async def refusal(self) -> str | None:
        return self.reason


class Rig:
    def __init__(self, waker: Waker, store: NewsStore, clock_: FixedClock) -> None:
        self.waker = waker
        self.store = store
        self.clock = clock_
        self.sender = Sender()
        self.checker = Checker()
        self.starter = Starter()
        self.budget = Budget()
        self.briefing: Briefing


@asynccontextmanager
async def rig(
    tmp_path: Path,
    at: datetime = NOW,
    *,
    sender: Sender | None = None,
    checker: Checker | None = None,
    budget: Budget | None = None,
    kinds: tuple[str, ...] = ("news", "lite"),
    prefs: NotifyPrefs | None = None,
    **settings: object,
) -> AsyncIterator[Rig]:
    store = await NewsStore.open(tmp_path / "meetings.db")
    fake_clock = clock(at)
    sender = sender or Sender()
    checker = checker or Checker()
    starter = Starter()
    budget = budget or Budget()
    waker_settings = WakerSettings.model_validate(settings)
    briefing = Briefing(
        store,
        BriefingSettings(),
        fake_clock,
        same_story_similarity=waker_settings.same_story_similarity,
    )
    waker = Waker(
        settings=waker_settings,
        store=store,
        clock=fake_clock,
        calendar=TradingCalendar(),
        watch=_watch,
        budget=budget,
        notifier=sender,
        checker=checker,
        starter=starter,
        meeting_kinds=lambda: kinds,
        briefing=briefing,
        prefs=prefs,
    )
    made = Rig(waker, store, fake_clock)
    made.briefing = briefing
    made.sender, made.checker, made.starter, made.budget = (
        sender,
        checker,
        starter,
        budget,
    )
    try:
        yield made
    finally:
        await store.close()


def verdict(
    score: int = 9, urgency: Urgency = Urgency.NOW, **changes: object
) -> Verdict:
    values: dict[str, object] = {
        "score": score,
        "scope": Scope.SYMBOL,
        "direction": Direction.BEARISH,
        "urgency": urgency,
        "affected_symbols": (),
        "reason": "Model reasoning that must never reach the phone.",
        "origin": "llm",
        "triaged_at": NOW,
        **changes,
    }
    return Verdict.model_validate(values)


async def saved(rig_: Rig, item: NewsItem) -> NewsItem:
    await rig_.store.add_item(item, passed_filter=True, filter_reason="test")
    return item


STORY = "Acme Widgets recalls its flagship product line"


async def test_below_threshold_or_wrong_urgency_does_nothing(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY))
        assert await r.waker.consider(item, verdict(score=7)) is None
        assert await r.waker.consider(item, verdict(9, Urgency.WATCH)) is None
        assert await r.store.alerts() == []
        assert r.sender.notices == []


async def test_a_qualifying_item_notifies_checks_and_starts_a_news_meeting(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY, source="alpaca"))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.MEETING
        assert alert.meeting_id == "meeting1"
        assert r.starter.started == [("news", ["ACME"], f"news:{item.item_id}")]
        (stored,) = await r.store.alerts()
        assert stored.action is AlertAction.MEETING
        assert stored.meeting_id == "meeting1"
        (message,) = r.sender.notices
        assert isinstance(message, RichMessage)
        assert message.kind is NoticeKind.NEWS
        assert message.title == f"🚨 {STORY}"
        text = message.plain()
        assert "Alpaca" in text
        assert "A meeting is about to start" in text
        material = " ".join(r.checker.materials[0])
        assert STORY in material
        assert "Held symbols: ACME" in material


async def test_a_very_long_headline_is_cut_in_the_push(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item("A" * 250))
        await r.waker.consider(item, verdict())
        (message,) = r.sender.notices
        assert len(message.title) <= 100
        assert message.title.endswith("…")
        assert isinstance(message, RichMessage)
        assert message.body().startswith("🚨 " + "A" * 250)


async def test_manager_holding_leaves_a_notified_alert_and_no_meeting(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, checker=Checker(escalate=False)) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.NOTIFIED
        assert r.starter.started == []


async def test_a_failing_check_starts_no_meeting(tmp_path: Path) -> None:
    async with rig(tmp_path, checker=Checker(error=RuntimeError("down"))) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.NOTIFIED
        assert r.starter.started == []


async def test_a_failing_push_does_not_stop_the_check(tmp_path: Path) -> None:
    async with rig(tmp_path, sender=Sender(fail=True)) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.MEETING


async def test_notify_can_be_switched_off(tmp_path: Path) -> None:
    async with rig(tmp_path, notify=False) as r:
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict())
        assert r.sender.notices == []
        assert len(r.starter.started) == 1


# --- window and DST ---


@pytest.mark.parametrize(
    ("at", "inside"),
    [
        # Tuesday 2026-12-08 (EST, UTC-5): window 04:00 to 16:00 New York.
        (datetime(2026, 12, 8, 8, 59, tzinfo=UTC), False),  # 03:59
        (datetime(2026, 12, 8, 9, 0, tzinfo=UTC), True),  # 04:00
        (datetime(2026, 12, 8, 20, 59, tzinfo=UTC), True),  # 15:59
        (datetime(2026, 12, 8, 21, 0, tzinfo=UTC), False),  # 16:00
        # Saturday and a holiday (Thanksgiving 2026-11-26).
        (datetime(2026, 12, 5, 15, 0, tzinfo=UTC), False),
        (datetime(2026, 11, 26, 15, 0, tzinfo=UTC), False),
        # Friday 2027-11-05 is still EDT (UTC-4): 08:30 UTC is 04:30.
        (datetime(2027, 11, 5, 8, 30, tzinfo=UTC), True),
        # Monday 2027-11-08 is EST after the change: 08:30 UTC is 03:30.
        (datetime(2027, 11, 8, 8, 30, tzinfo=UTC), False),
        (datetime(2027, 11, 8, 9, 30, tzinfo=UTC), True),
    ],
)
async def test_alert_window_follows_new_york_time_including_dst(
    tmp_path: Path, at: datetime, inside: bool
) -> None:
    async with rig(tmp_path, at) as r:
        item = await saved(r, make_item(STORY, published_at=at))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        if inside:
            assert alert.action is AlertAction.MEETING
        else:
            assert alert.action is AlertAction.RECORDED
            assert alert.note == "outside the alert window"
            assert r.sender.notices == []
            assert r.starter.started == []


async def test_weekend_window_can_be_opened(tmp_path: Path) -> None:
    saturday = datetime(2026, 12, 5, 15, 0, tzinfo=UTC)
    async with rig(tmp_path, saturday, trading_days_only=False) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.MEETING


# --- cap, cooldown, same story ---


async def test_daily_cap_counts_wakes_only(tmp_path: Path) -> None:
    async with rig(tmp_path, max_per_day=2, cooldown_minutes=0) as r:
        actions: list[AlertAction] = []
        for n in range(3):
            item = await saved(
                r, make_item(f"Distinct topic number {n} " + "x" * n * 9)
            )
            alert = await r.waker.consider(item, verdict())
            assert alert is not None
            actions.append(alert.action)
        assert actions == [
            AlertAction.MEETING,
            AlertAction.MEETING,
            AlertAction.RECORDED,
        ]
        last = (await r.store.alerts(limit=1))[0]
        assert last.note == "daily alert cap reached"


async def test_yesterdays_alerts_do_not_count_against_today(tmp_path: Path) -> None:
    async with rig(tmp_path, max_per_day=1, cooldown_minutes=0) as r:
        first = await saved(r, make_item("Yesterday topic about widgets"))
        r.clock.advance(-24 * 3600)
        await r.waker.consider(first, verdict())
        r.clock.advance(24 * 3600)
        second = await saved(r, make_item("Today topic about gadgets"))
        alert = await r.waker.consider(second, verdict())
        assert alert is not None
        assert alert.action is AlertAction.MEETING


async def test_cooldown_blocks_then_releases(tmp_path: Path) -> None:
    async with rig(tmp_path, cooldown_minutes=30) as r:
        first = await saved(r, make_item("First topic about widgets"))
        second = await saved(r, make_item("Second topic about gadgets"))
        third = await saved(r, make_item("Third topic about sprockets"))
        assert (await r.waker.consider(first, verdict())).action is AlertAction.MEETING  # pyright: ignore[reportOptionalMemberAccess]
        r.clock.advance(10 * 60)
        blocked = await r.waker.consider(second, verdict())
        assert blocked is not None
        assert blocked.action is AlertAction.RECORDED
        assert blocked.note == "cooldown after the last alert"
        r.clock.advance(21 * 60)
        released = await r.waker.consider(third, verdict())
        assert released is not None
        assert released.action is AlertAction.MEETING
        assert len(r.starter.started) == 2


async def test_the_same_story_does_not_wake_twice(tmp_path: Path) -> None:
    async with rig(tmp_path, cooldown_minutes=0) as r:
        first = await saved(
            r, make_item("Acme Widgets recalls flagship product line worldwide")
        )
        again = await saved(
            r,
            make_item("Acme Widgets recalls its flagship product line", item_id="x:2"),
        )
        await r.waker.consider(first, verdict())
        repeat = await r.waker.consider(again, verdict())
        assert repeat is not None
        assert repeat.action is AlertAction.RECORDED
        assert repeat.note == "same story as an earlier alert today"
        assert len(r.starter.started) == 1


# --- budget and meeting choice ---


async def test_budget_exhausted_notifies_but_starts_no_meeting_and_asks_no_one(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, budget=Budget("daily LLM budget reached")) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.NOTIFIED
        assert len(r.sender.notices) == 1
        assert r.checker.materials == []
        assert r.starter.started == []


async def test_meeting_kind_falls_back_to_the_first_one_that_exists(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, kinds=("lite", "premarket")) as r:
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict())
        assert r.starter.started[0][0] == "lite"


async def test_no_matching_meeting_kind_means_alert_only(tmp_path: Path) -> None:
    async with rig(tmp_path, kinds=("premarket",)) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        assert alert is not None
        assert alert.action is AlertAction.NOTIFIED
        assert r.checker.materials == []


async def test_meeting_symbols_are_limited_to_tradable_names(tmp_path: Path) -> None:
    async with rig(tmp_path, max_symbols=2) as r:
        item = await saved(r, make_item(STORY, symbols=("ZETA", "ACME")))
        await r.waker.consider(item, verdict(affected_symbols=("BOLT", "SPY", "EVIL")))
        (_, symbols, _) = r.starter.started[0]
        assert symbols == ["ACME", "BOLT"]


async def test_a_broad_item_takes_the_held_symbols(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        item = await saved(
            r, make_item("Fed raises rates", category=Category.MACRO, symbols=())
        )
        await r.waker.consider(item, verdict(scope=Scope.MARKET))
        assert r.starter.started[0][1] == ["ACME"]


async def test_no_symbol_to_discuss_means_no_meeting(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        r.waker._watch = _no_holdings  # pyright: ignore[reportPrivateUsage]
        item = await saved(
            r, make_item("Fed raises rates", category=Category.MACRO, symbols=())
        )
        alert = await r.waker.consider(item, verdict(scope=Scope.MARKET))
        assert alert is not None
        assert alert.action is AlertAction.NOTIFIED
        assert r.checker.materials == []


async def _no_holdings() -> WatchSets:
    return WatchSets()


# --- calendar heads-ups ---


async def test_calendar_items_push_only_and_do_not_use_the_cap(tmp_path: Path) -> None:
    async with rig(tmp_path, max_per_day=1, cooldown_minutes=60) as r:
        calendar = await saved(
            r,
            make_item(
                "Employment Situation release in 30 minutes",
                category=Category.CALENDAR,
                symbols=(),
                official=True,
                source="bls",
            ),
        )
        alert = await r.waker.consider(calendar, verdict(score=8))
        assert alert is not None
        assert alert.action is AlertAction.HEADS_UP
        assert len(r.sender.notices) == 1
        assert r.checker.materials == []
        news = await saved(r, make_item(STORY))
        later = await r.waker.consider(news, verdict())
        assert later is not None
        assert later.action is AlertAction.MEETING


async def test_calendar_heads_up_respects_the_window(tmp_path: Path) -> None:
    night = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)
    async with rig(tmp_path, night) as r:
        calendar = await saved(
            r,
            make_item(
                "Consumer Price Index release in 30 minutes",
                category=Category.CALENDAR,
                symbols=(),
                official=True,
                source="bls",
            ),
        )
        alert = await r.waker.consider(calendar, verdict(score=8))
        assert alert is not None
        assert alert.action is AlertAction.RECORDED
        assert r.sender.notices == []


def test_window_settings_must_be_ordered() -> None:
    with pytest.raises(ValueError, match="window_start"):
        WakerSettings.model_validate({"window_start": "16:00", "window_end": "04:00"})
