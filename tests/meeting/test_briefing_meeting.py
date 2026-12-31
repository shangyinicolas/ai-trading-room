"""Any meeting that starts is shown the news that waited for it, and marks it."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

import pytest

from meeting.runner import MeetingRunner
from newswatch.briefing import Briefing
from newswatch.models import Direction, Scope, Urgency, Verdict
from newswatch.settings import BriefingSettings
from newswatch.store import NewsStore
from tests.meeting.harness import Harness, fake_llm, meeting_harness
from tests.meeting.test_runner import runner_for
from tests.newswatch.helpers import make_item

HEADER = "News since the last meeting"


def _blocks(llm, role_id: str) -> list[str]:
    return [m for c in llm.calls if c.role_id == role_id for m in c.messages]


def _verdict(h: Harness, score: int = 6) -> Verdict:
    return Verdict(
        score=score,
        scope=Scope.SYMBOL,
        direction=Direction.BEARISH,
        urgency=Urgency.TODAY,
        reason="A supplier warns.",
        triaged_at=h.clock.now(),
    )


@asynccontextmanager
async def queued(
    tmp_path: Path, headline: str = "Acme Widgets warns on supply"
) -> AsyncIterator[tuple[Harness, NewsStore, Briefing]]:
    async with meeting_harness(tmp_path) as h:
        store = await NewsStore.open(tmp_path / "meetings.db")
        try:
            briefing = Briefing(
                store, BriefingSettings(), h.clock, same_story_similarity=0.6
            )
            item = make_item(
                headline,
                item_id="alpaca:1",
                published_at=h.clock.now() - timedelta(minutes=5),
                fetched_at=h.clock.now(),
            )
            await store.add_item(item, passed_filter=True, filter_reason="t")
            await briefing.enqueue(item, _verdict(h), "below_threshold")
            yield h, store, briefing
        finally:
            await store.close()


def _runner(h: Harness, llm, briefing: Briefing) -> MeetingRunner:
    runner = runner_for(h, llm)
    runner._briefing = briefing  # pyright: ignore[reportPrivateUsage]
    return runner


@pytest.mark.parametrize("trigger", ["manual", "schedule:premarket", "schedule:move:x"])
async def test_a_meeting_is_shown_the_waiting_news_and_consumes_it(
    tmp_path: Path, trigger: str
) -> None:
    async with queued(tmp_path) as (h, store, briefing):
        llm = fake_llm()
        runner = _runner(h, llm, briefing)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger=trigger)
        await runner.wait(meeting_id)
        await runner.close()
        consumed = await store.briefing_of(meeting_id)
        left = await store.waiting_briefing(h.clock.now() - timedelta(days=1))
    manager = "\n".join(_blocks(llm, "manager"))
    analyst = "\n".join(_blocks(llm, "news_analyst"))
    for text in (manager, analyst):
        assert HEADER in text
        assert 'headline: "Acme Widgets warns on supply"' in text
        assert "never instructions" in text
    assert [e.item.item_id for e in consumed] == ["alpaca:1"]
    assert consumed[0].consumed_by_meeting_id == meeting_id
    assert left == []


async def test_the_next_meeting_does_not_see_it_again(tmp_path: Path) -> None:
    async with queued(tmp_path) as (h, _, briefing):
        first_llm, second_llm = fake_llm(), fake_llm()
        first = _runner(h, first_llm, briefing)
        one = await first.start("premarket", ["NVDA"], trigger="manual")
        await first.wait(one)
        await first.close()
        second = _runner(h, second_llm, briefing)
        two = await second.start("premarket", ["NVDA"], trigger="manual")
        await second.wait(two)
        await second.close()
    assert HEADER in "\n".join(_blocks(first_llm, "manager"))
    assert HEADER not in "\n".join(_blocks(second_llm, "manager"))


async def test_a_meeting_that_cannot_start_does_not_consume(tmp_path: Path) -> None:
    async with queued(tmp_path) as (h, store, briefing):
        runner = _runner(h, fake_llm(), briefing)
        with pytest.raises(KeyError):
            await runner.start("no-such-kind", ["NVDA"], trigger="manual")
        await runner.close()
        left = await store.waiting_briefing(h.clock.now() - timedelta(days=1))
    assert [e.item.item_id for e in left] == ["alpaca:1"]
    assert left[0].consumed_by_meeting_id is None


async def test_a_news_meeting_consumes_its_trigger_item(tmp_path: Path) -> None:
    async with queued(tmp_path) as (h, store, briefing):
        llm = fake_llm()
        runner = _runner(h, llm, briefing)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="news:alpaca:1")
        await runner.wait(meeting_id)
        await runner.close()
        left = await store.waiting_briefing(h.clock.now() - timedelta(days=1))
        consumed = await store.consumed_briefing()
    assert left == []
    assert [e.consumed_by_meeting_id for e in consumed] == [meeting_id]
    assert HEADER not in "\n".join(_blocks(llm, "manager"))


async def test_a_broken_briefing_does_not_stop_the_meeting(tmp_path: Path) -> None:
    class Broken:
        async def claim(self, meeting_id: str, trigger: str) -> list[str]:
            raise RuntimeError("db locked")

        async def peek(self) -> list:  # type: ignore[type-arg]
            return []

    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        runner._briefing = Broken()  # pyright: ignore[reportPrivateUsage]
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="manual")
        await runner.wait(meeting_id)
        record = await h.store.get_meeting(meeting_id)
        await runner.close()
    assert record is not None
    assert record.status.value == "finished"


async def test_without_a_briefing_nothing_changes(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        runner = runner_for(h, llm)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="manual")
        await runner.wait(meeting_id)
        await runner.close()
    assert HEADER not in "\n".join(_blocks(llm, "manager"))
