"""The store, the hub's deduplication and filtering, the rule filter, earnings."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import pytest

from core.calendar import TradingCalendar
from core.clock import FixedClock
from mcp_servers.data.models import Unavailable
from newswatch.earnings import EarningsClassifier, EarningsWatch
from newswatch.hub import NewsHub
from newswatch.models import (
    Alert,
    AlertAction,
    Category,
    Direction,
    Scope,
    Urgency,
    Verdict,
    headline_hash,
    headline_tokens,
    similarity,
)
from newswatch.rules import Decision, RuleFilter, WatchSets
from newswatch.settings import (
    EarningsSettings,
    FilterSettings,
    NewsWatchSettings,
)
from newswatch.store import NewsStore
from tests.newswatch.helpers import NOW, clock, make_item

WATCH = WatchSets(
    holdings=frozenset({"ACME"}),
    listed=frozenset({"BOLT"}),
    benchmarks=frozenset({"SPY"}),
    mega_caps=frozenset({"MEGA"}),
)


async def _watch() -> WatchSets:
    return WATCH


@asynccontextmanager
async def store_at(tmp_path: Path) -> AsyncIterator[NewsStore]:
    store = await NewsStore.open(tmp_path / "meetings.db")
    try:
        yield store
    finally:
        await store.close()


def make_hub(store: NewsStore, fake_clock: FixedClock, **changes: object) -> NewsHub:
    settings = NewsWatchSettings.model_validate(changes)
    return NewsHub(
        store,
        settings,
        fake_clock,
        _watch,
        EarningsClassifier(settings.earnings),
        RuleFilter(settings.filter),
    )


# --- text similarity ---


def test_hash_ignores_case_punctuation_and_order() -> None:
    assert headline_hash("Acme Widgets, Inc. Raises Outlook!") == headline_hash(
        "raises outlook: acme widgets inc"
    )
    assert headline_hash("Acme raises outlook") != headline_hash("Acme cuts outlook")


def test_similarity_bounds() -> None:
    assert similarity(headline_tokens("a b c"), headline_tokens("a b c")) == 1.0
    assert similarity(headline_tokens("alpha"), headline_tokens("omega")) == 0.0
    assert similarity(frozenset(), headline_tokens("alpha")) == 0.0


# --- store ---


async def test_store_round_trips_items_verdicts_and_filters(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        macro = make_item(
            "Fed holds rates",
            category=Category.MACRO,
            symbols=(),
            official=True,
            source="fed",
        )
        stock = make_item("Acme news", published_at=NOW - timedelta(hours=1))
        assert await store.add_item(macro, passed_filter=True, filter_reason="official")
        assert await store.add_item(stock, passed_filter=False, filter_reason="no")
        assert not await store.add_item(
            stock, passed_filter=True, filter_reason="again"
        )
        verdict = Verdict(
            score=9,
            scope=Scope.MARKET,
            direction=Direction.BEARISH,
            urgency=Urgency.NOW,
            affected_symbols=("ACME",),
            reason="Rates held.",
            triaged_at=NOW,
        )
        await store.set_verdict(macro.item_id, verdict)
        everything = await store.items()
        assert [s.item.item_id for s in everything] == [
            macro.item_id,
            stock.item_id,
        ]
        assert everything[0].verdict == verdict
        passed = await store.items(passed_only=True)
        assert [s.item.item_id for s in passed] == [macro.item_id]
        assert len(await store.items(category=Category.MACRO)) == 1
        assert len(await store.items(min_score=9)) == 1
        assert await store.items(min_score=10) == []
        assert len(await store.items(since=NOW - timedelta(minutes=5))) == 1
        assert everything[0].item.published_at.tzinfo is not None


async def test_retention_deletes_old_items_and_alerts(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        old = make_item("Old", fetched_at=NOW - timedelta(days=20))
        new = make_item("New", fetched_at=NOW)
        await store.add_item(old, passed_filter=True, filter_reason="")
        await store.add_item(new, passed_filter=True, filter_reason="")
        await store.add_alert(
            Alert(
                item_id=old.item_id,
                score=9,
                action=AlertAction.RECORDED,
                note="x",
                at=NOW - timedelta(days=20),
            )
        )
        await store.add_alert(
            Alert(
                item_id=new.item_id,
                score=9,
                action=AlertAction.NOTIFIED,
                note="",
                at=NOW,
            )
        )
        removed = await store.purge_before(NOW - timedelta(days=14))
        assert removed == 1
        assert [s.item.item_id for s in await store.items()] == [new.item_id]
        assert len(await store.alerts()) == 1


async def test_alert_can_be_attached_to_a_meeting(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        alert_id = await store.add_alert(
            Alert(item_id="x", score=9, action=AlertAction.NOTIFIED, note="", at=NOW)
        )
        await store.attach_meeting(alert_id, "meet1")
        (alert,) = await store.alerts()
    assert alert.action is AlertAction.MEETING
    assert alert.meeting_id == "meet1"


async def test_news_tables_live_in_the_meeting_database(tmp_path: Path) -> None:
    from meeting.store import MeetingStore

    path = tmp_path / "meetings.db"
    meeting = await MeetingStore.open(path)
    news = await NewsStore.open(path)
    try:
        await news.add_item(make_item(), passed_filter=True, filter_reason="")
        assert await meeting.list_meetings(5) == []
        assert len(await news.items()) == 1
    finally:
        await news.close()
        await meeting.close()


# --- hub ---


async def test_hub_returns_new_passing_items_and_stores_all(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock())
        held = make_item("Acme announces a new factory", symbols=("ACME",))
        other = make_item("Zeta Corp changes its logo", symbols=("ZETA",))
        fresh = await hub.ingest([held, other])
        assert [c.item.item_id for c in fresh] == [held.item_id]
        assert fresh[0].decision.priority == 2
        stored = await store.items()
        assert len(stored) == 2
        assert [s.passed_filter for s in stored].count(True) == 1


async def test_same_item_id_is_not_ingested_twice(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock())
        item = make_item()
        assert len(await hub.ingest([item])) == 1
        assert await hub.ingest([item]) == []


async def test_same_normalized_headline_from_another_source_is_a_duplicate(
    tmp_path: Path,
) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock())
        first = make_item("Acme Raises Outlook", item_id="alpaca:1")
        second = make_item("acme raises outlook!", item_id="other:9")
        assert len(await hub.ingest([first])) == 1
        assert await hub.ingest([second]) == []
        assert len(await store.items()) == 1


async def test_near_duplicate_within_the_window_is_dropped(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        fake_clock = clock()
        hub = make_hub(store, fake_clock, near_duplicate_minutes=60)
        base = "Acme Widgets raises full year outlook on strong demand today"
        near = "Acme Widgets raises full year outlook on strong demand"
        distinct = "Acme Widgets recalls a product line in two countries"
        assert len(await hub.ingest([make_item(base, item_id="a:1")])) == 1
        assert await hub.ingest([make_item(near, item_id="a:2")]) == []
        assert len(await hub.ingest([make_item(distinct, item_id="a:3")])) == 1


async def test_near_duplicate_window_expires(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        fake_clock = clock()
        hub = make_hub(store, fake_clock, near_duplicate_minutes=30)
        base = "Acme Widgets raises full year outlook on strong demand today"
        near = "Acme Widgets raises full year outlook on strong demand"
        await hub.ingest([make_item(base, item_id="a:1")])
        fake_clock.advance(31 * 60)
        later = make_item(near, item_id="a:2", published_at=fake_clock.now())
        assert len(await hub.ingest([later])) == 1


async def test_duplicates_inside_one_batch_are_caught(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock())
        batch = [
            make_item("Acme Widgets raises outlook", item_id="a:1"),
            make_item("Acme Widgets raises outlook", item_id="b:1"),
        ]
        assert len(await hub.ingest(batch)) == 1


async def test_window_is_rebuilt_from_the_store_after_a_restart(
    tmp_path: Path,
) -> None:
    async with store_at(tmp_path) as store:
        fake_clock = clock()
        base = "Acme Widgets raises full year outlook on strong demand today"
        near = "Acme Widgets raises full year outlook on strong demand"
        await make_hub(store, fake_clock).ingest([make_item(base, item_id="a:1")])
        restarted = make_hub(store, fake_clock)
        assert await restarted.ingest([make_item(near, item_id="a:2")]) == []


async def test_old_items_are_stored_but_not_sent_on(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock(), max_item_age_minutes=60)
        old = make_item(
            "Acme backfilled story", published_at=NOW - timedelta(minutes=61)
        )
        assert await hub.ingest([old]) == []
        (stored,) = await store.items()
        assert stored.passed_filter is False
        assert "older" in stored.filter_reason


async def test_results_headline_becomes_an_earnings_item(tmp_path: Path) -> None:
    async with store_at(tmp_path) as store:
        hub = make_hub(store, clock())
        item = make_item("Acme Widgets reports Q3 EPS of $1.20, raises outlook")
        (candidate,) = await hub.ingest([item])
        assert candidate.item.category is Category.EARNINGS
        (stored,) = await store.items()
        assert stored.item.category is Category.EARNINGS


# --- rule filter ---


def _decide(item_kwargs: dict[str, object], watch: WatchSets = WATCH) -> Decision:
    rules = RuleFilter(FilterSettings())
    return rules.decide(make_item(**item_kwargs), watch, NOW)  # pyright: ignore[reportArgumentType]


def test_official_macro_always_passes_with_top_priority() -> None:
    found = _decide(
        {
            "headline": "Routine notice",
            "symbols": (),
            "category": Category.MACRO,
            "official": True,
            "source": "fed",
        }
    )
    assert found == Decision(True, "official macro or policy item", 2)


def test_unofficial_macro_category_needs_a_keyword() -> None:
    found = _decide(
        {"headline": "Routine notice", "symbols": (), "category": Category.MACRO}
    )
    assert not found.passed


@pytest.mark.parametrize(
    ("symbols", "priority", "reason"),
    [
        (("ACME",), 2, "held"),
        (("BOLT",), 1, "listed"),
        (("SPY",), 1, "benchmark"),
        (("MEGA",), 1, "benchmark"),
    ],
)
def test_watched_symbols_pass_by_priority(
    symbols: tuple[str, ...], priority: int, reason: str
) -> None:
    found = _decide({"headline": "Some story", "symbols": symbols})
    assert found.passed
    assert found.priority == priority
    assert reason in found.reason


def test_unwatched_symbol_without_keyword_is_dropped() -> None:
    assert not _decide(
        {"headline": "Zeta recolours its logo", "symbols": ("ZETA",)}
    ).passed


def test_keyword_passes_a_headline_without_symbols() -> None:
    found = _decide({"headline": "New tariff on imports announced", "symbols": ()})
    assert found == Decision(True, "macro keyword", 1)


def test_keywords_match_whole_words_only() -> None:
    assert not _decide(
        {"headline": "Discipline in cpilot programs", "symbols": ()}
    ).passed


def test_earnings_of_a_held_name_has_top_priority() -> None:
    found = _decide(
        {
            "headline": "Acme reports Q3 EPS",
            "category": Category.EARNINGS,
            "symbols": ("ACME",),
        }
    )
    assert found.priority == 2


def test_hourly_cap_spares_priority_items_up_to_twice_the_cap() -> None:
    rules = RuleFilter(FilterSettings(max_per_hour=2))
    low = [make_item(f"Story {n} about spy", symbols=("SPY",)) for n in range(4)]
    held = [make_item(f"Held story {n}", symbols=("ACME",)) for n in range(4)]
    results = [rules.decide(i, WATCH, NOW).passed for i in low[:3]]
    assert results == [True, True, False]
    assert rules.decide(held[0], WATCH, NOW).passed
    assert rules.decide(held[1], WATCH, NOW).passed
    assert not rules.decide(held[2], WATCH, NOW).passed  # twice the cap reached
    assert rules.decide(low[3], WATCH, NOW + timedelta(hours=1)).passed


def test_high_impact_keywords() -> None:
    rules = RuleFilter(FilterSettings())
    assert rules.high_impact(make_item("FOMC raises the federal funds rate"))
    assert not rules.high_impact(make_item("Nominations sent to the Senate"))


# --- earnings ---


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        ("Acme Widgets Reports Third Quarter Results", True),
        ("Acme Q3 EPS beats estimates", True),
        ("Acme raises full-year outlook", True),
        ("Acme lowers its guidance", True),
        ("Acme files 8-K (item 2.02, results of operations)", True),
        ("Acme opens a new office", False),
        ("Analyst upgrades Acme", False),
    ],
)
def test_results_patterns(headline: str, expected: bool) -> None:
    classifier = EarningsClassifier(EarningsSettings())
    assert classifier.is_results(make_item(headline)) is expected


def test_macro_items_are_never_reclassified_as_earnings() -> None:
    classifier = EarningsClassifier(EarningsSettings())
    item = make_item(
        "Bank reports Q3 earnings", category=Category.MACRO, symbols=("ACME",)
    )
    assert classifier.classify(item).category is Category.MACRO


class FakeDates:
    def __init__(self, dates: dict[str, date | Unavailable | None]) -> None:
        self.dates = dates

    async def next_earnings(self, symbol: str) -> date | Unavailable | None:
        return self.dates.get(symbol)


async def test_earnings_watch_announces_today_and_tomorrow_once_per_date() -> None:
    fake_clock = clock()
    watch = EarningsWatch(
        FakeDates(
            {
                "ACME": date(2026, 12, 9),
                "BOLT": date(2026, 12, 8),
                "CORE": date(2026, 12, 20),
                "DOWN": Unavailable(reason="x", source="y"),
            }
        ),
        _watch_with(("ACME", "BOLT", "CORE", "DOWN")),
        EarningsSettings(),
        fake_clock,
        TradingCalendar(),
    )
    items = await watch.due_items()
    headlines = sorted(i.headline for i in items)
    assert headlines == [
        "ACME reports earnings tomorrow (2026-12-09)",
        "BOLT reports earnings today (2026-12-08)",
    ]
    assert all(i.category is Category.CALENDAR and i.official for i in items)
    again = await watch.due_items()
    assert [i.item_id for i in again] == [i.item_id for i in items]


async def test_earnings_watch_days_ahead_zero_skips_tomorrow() -> None:
    watch = EarningsWatch(
        FakeDates({"ACME": date(2026, 12, 9)}),
        _watch_with(("ACME",)),
        EarningsSettings(days_ahead=0),
        clock(),
        TradingCalendar(),
    )
    assert await watch.due_items() == []


def _watch_with(symbols: tuple[str, ...]):
    async def watch() -> WatchSets:
        return WatchSets(holdings=frozenset(symbols))

    return watch
