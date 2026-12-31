import asyncio
from collections import Counter
from datetime import timedelta
from pathlib import Path

import pytest

from meeting.events import Event, EventType
from meeting.fake_llm import FakeLlm
from meeting.runner import MeetingRunner
from meeting.store import MeetingStatus
from tests.meeting.harness import (
    BEFORE_OPEN,
    Harness,
    buy,
    fake_llm,
    meeting_harness,
    of_type,
)


class SimulatedCrash(BaseException):
    """Escapes every ``except Exception``, like the process dying mid-stage."""


def runner_for(h: Harness, llm: FakeLlm, **overrides: object) -> MeetingRunner:
    meetings = h.meetings
    if overrides:
        kinds = {
            name: kind.model_copy(update=overrides)
            for name, kind in meetings.meetings.items()
        }
        meetings = meetings.model_copy(update={"meetings": kinds})
    return MeetingRunner(
        store=h.store,
        events=h.events,
        checkpoint_path=h.tmp_path / "checkpoints.db",
        llm=llm,
        readonly=h.readonly,
        trading=h.trading,
        roles=h.roles,
        meetings=meetings,
        universe=h.universe,
        risk=h.risk,
        allow_fractional_shares=False,
        pricing=h.pricing,
        clock=h.clock,
        project_root=Path(__file__).resolve().parents[2],
    )


async def test_start_runs_meeting_to_finished(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="test")
        await runner.wait(meeting_id)
        record = await h.store.get_meeting(meeting_id)
        await runner.close()
    assert record is not None
    assert record.status is MeetingStatus.FINISHED
    assert record.ended_at is not None


def _shape(
    events: list[Event],
) -> tuple[Counter[tuple[str, str | None]], Counter[tuple[str, str | None]]]:
    talk = Counter(
        (e.sender, e.symbol)
        for e in events
        if e.type in (EventType.SPEECH, EventType.DECISION, EventType.ORDER_STATUS)
    )
    stages = Counter(
        (e.content["stage"], e.symbol) for e in of_type(events, EventType.STATUS)
    )
    return talk, stages


async def test_resume_after_crash_does_not_repeat_stages_or_events(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path / "clean") as h:
        clean = runner_for(h, fake_llm(trader=[buy("NVDA")]))
        clean_id = await clean.start("premarket", ["NVDA", "SPY"], trigger="test")
        await clean.wait(clean_id)
        expected = _shape(await h.store.events(clean_id))
        await clean.close()

    async with meeting_harness(tmp_path / "crash") as h:
        first = runner_for(h, fake_llm(trader=[buy("NVDA"), SimulatedCrash()]))
        meeting_id = await first.start("premarket", ["NVDA", "SPY"], trigger="test")
        with pytest.raises(SimulatedCrash):
            await first.wait(meeting_id)
        record = await h.store.get_meeting(meeting_id)
        assert record is not None
        assert record.status is MeetingStatus.RUNNING

        healthy = fake_llm()
        second = runner_for(h, healthy)
        assert await second.resume_unfinished() == [meeting_id]
        await second.wait(meeting_id)
        events = await h.store.events(meeting_id)
        await second.close()
    assert _shape(events) == expected
    # Stages finished before the crash were not asked again.
    assert not any(
        c.role_id == "technical_analyst" and c.symbol == "NVDA" for c in healthy.calls
    )


async def test_stale_running_meeting_is_abandoned(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        crashing = fake_llm(manager=[SimulatedCrash()])
        first = runner_for(h, crashing)
        meeting_id = await first.start("premarket", ["NVDA"], trigger="test")
        with pytest.raises(SimulatedCrash):
            await first.wait(meeting_id)
        h.clock.advance(timedelta(hours=1).total_seconds())
        second = runner_for(h, fake_llm())
        assert await second.resume_unfinished() == []
        record = await h.store.get_meeting(meeting_id)
        events = await h.store.events(meeting_id)
        await second.close()
    assert record is not None
    assert record.status is MeetingStatus.ABANDONED
    assert "abandoned" in of_type(events, EventType.ERROR)[-1].content["message"]


async def test_meeting_timeout_holds_remaining_symbols(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        slow = FakeLlm(delay_s=0.05)
        runner = runner_for(h, slow, meeting_timeout_s=1)
        meeting_id = await runner.start(
            "premarket", ["NVDA", "SPY", "QQQ"], trigger="t"
        )
        await asyncio.wait_for(runner.wait(meeting_id), timeout=10)
        record = await h.store.get_meeting(meeting_id)
        events = await h.store.events(meeting_id)
        queued = await h.store.queued_orders(meeting_id)
        await runner.close()
    assert record is not None
    assert record.status is MeetingStatus.FINISHED
    assert "timed out" in of_type(events, EventType.ERROR)[-1].content["message"]
    assert queued == []


async def test_post_message_reaches_running_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm(), countdown_s=None)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="test")
        await runner.post_message(meeting_id, "keep it small")
        await runner.wait(meeting_id)
        events = await h.store.events(meeting_id)
        await runner.close()
    assert [e.content["text"] for e in of_type(events, EventType.USER_MESSAGE)] == [
        "keep it small"
    ]


async def test_post_message_to_unknown_meeting_raises(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        with pytest.raises(KeyError):
            await runner.post_message("nope", "hello")
        await runner.close()


async def test_ask_manager_without_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=["You hold no positions."])
        runner = runner_for(h, llm)
        answer = await runner.ask_manager("what do I hold?")
        await runner.close()
    assert answer == "You hold no positions."
    (call,) = llm.calls
    assert any("cash" in m.lower() for m in call.messages)
