"""The finished-meeting push: once per meeting, from stored facts, honest when
there is no conclusion, and never raising."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from core.domain import Rating, Side
from meeting.attendance_rules import AttendanceReview
from meeting.conclusion_push import ConclusionPusher
from meeting.events import SYSTEM, EventType
from meeting.fake_llm import FakeLlm
from meeting.store import (
    MeetingRecord,
    MeetingStatus,
    MeetingStore,
    QueuedOrder,
    QueuedOrderStatus,
)
from notify.models import Notice, RichMessage
from notify.settings import NotifyPrefs
from tests.meeting.harness import Harness, buy, fake_llm, meeting_harness
from tests.meeting.test_runner import SimulatedCrash, runner_for

START = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
CPI = ("Consumer Price Index", datetime(2026, 12, 11, 13, 30, tzinfo=UTC))
NEXT = datetime(2026, 12, 11, 13, 30, tzinfo=UTC)

CONCLUSION = {
    "summary": "Hold both; the cut is already priced in. Nothing else to do.",
    "next_steps": ["Watch NVDA support"],
    "symbols": [
        {
            "symbol": "NVDA",
            "rating": "hold",
            "target_weight_pct": "0.1",
            "order_status": "none",
        }
    ],
}


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[Notice | RichMessage] = []
        self.fail = fail

    async def send(self, notice: Notice | RichMessage) -> bool:
        if self.fail:
            raise RuntimeError("push down")
        self.sent.append(notice)
        return True


async def _meeting(store: MeetingStore, meeting_id: str = "m-1") -> None:
    await store.create_meeting(
        MeetingRecord(
            meeting_id=meeting_id,
            kind="news",
            trigger="test",
            symbols=("NVDA",),
            status=MeetingStatus.RUNNING,
            started_at=START,
            ended_at=None,
        )
    )
    await store.set_meeting_status(
        meeting_id, MeetingStatus.FINISHED, START + timedelta(minutes=4)
    )


def pusher(h: Harness, sender: Recorder, **kwargs: object) -> ConclusionPusher:
    async def next_meeting(now: datetime) -> datetime | None:
        return NEXT

    values: dict[str, object] = {
        "next_meeting": next_meeting,
        "next_release": lambda now: CPI,
    }
    values.update(kwargs)
    return ConclusionPusher(
        store=h.store,
        notifier=sender,
        prefs=NotifyPrefs(),
        clock=h.clock,
        **values,  # type: ignore[arg-type]
    )


async def test_a_finished_meeting_pushes_its_conclusion(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert message.plain() == (
        "✅ Meeting result: no change, keep holding\n"
        "News meeting · took 4 min\n"
        "\n"
        "⚪ No change\n"
        "\n"
        "In one line\n"
        "Hold both; the cut is already priced in. Nothing else to do.\n"
        "\n"
        "Symbols\n"
        "NVDA Hold · no order\n"
        "\n"
        "Next\n"
        "· Watch NVDA support\n"
        "· Next scheduled meeting: Dec 11, 8:30 New York (UTC Dec 11, 13:30)\n"
        "· Next key data: Dec 11, 8:30 New York (UTC Dec 11, 13:30)"
        " Consumer Price Index"
    )


async def test_the_second_call_for_the_same_meeting_sends_nothing(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        both = pusher(h, sender)
        await asyncio.gather(
            both.conclude("m-1", "finished"), both.conclude("m-1", "finished")
        )
        await both.conclude("m-1", "finished")
        # A new pusher (a restarted backend) is stopped by the stored claim.
        await pusher(h, sender).conclude("m-1", "timeout")
    assert len(sender.sent) == 1


async def test_english_setting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    plain = sender.sent[0].plain()  # type: ignore[union-attr]
    assert plain.startswith("✅ Meeting result: no change, keep holding")
    assert "Next scheduled meeting: Dec 11, 8:30 New York" in plain


async def test_no_conclusion_and_a_normal_finish_sends_nothing(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
        assert sender.sent == []
        # And the claim was not used up: a later real conclusion can still go.
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await pusher(h, sender).conclude("m-1", "finished")
    assert len(sender.sent) == 1


@pytest.mark.parametrize("outcome", ["timeout", "failed", "interrupted"])
async def test_no_conclusion_after_a_bad_end_says_so_honestly(
    tmp_path: Path, outcome: str
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", outcome)
        await pusher(h, sender).conclude("m-1", outcome)
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert message.headline == "Meeting did not finish"
    assert "conclusion" in message.plain() or "time limit" in message.plain()


async def test_a_conclusion_wins_over_a_late_failure(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "failed")
    assert sender.sent[0].plain().startswith("✅")  # type: ignore[union-attr]


async def test_a_failing_sender_never_raises(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await pusher(h, Recorder(fail=True)).conclude("m-1", "finished")
        await pusher(h, Recorder()).conclude("unknown-meeting", "finished")


async def test_broken_extras_are_left_out_and_never_stop_the_push(
    tmp_path: Path,
) -> None:
    async def boom(now: datetime) -> datetime | None:
        raise RuntimeError("scheduler down")

    def boom_release(now: datetime) -> tuple[str, datetime] | None:
        raise RuntimeError("calendar down")

    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        await pusher(h, sender, next_meeting=boom).conclude("m-1", "finished")
        await _meeting(h.store, "m-2")
        await h.store.save_conclusion("m-2", CONCLUSION, START)
        await pusher(h, sender, next_release=boom_release).conclude("m-2", "finished")
    assert len(sender.sent) == 2
    first, second = (m.plain() for m in sender.sent)  # type: ignore[union-attr]
    assert first.startswith("✅")
    assert second.count("Next key data") == 0
    assert "Next scheduled meeting" in second


async def test_a_corrupt_conclusion_falls_back_to_a_plain_notice(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", {"summary": 5, "symbols": "bad"}, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, Notice)
    assert "Open the web page" in message.detail


def _queued(symbol: str, status: QueuedOrderStatus) -> QueuedOrder:
    return QueuedOrder(
        queue_id=f"q-{symbol}",
        meeting_id="m-1",
        decision_id=f"d-{symbol}",
        symbol=symbol,
        side=Side.BUY,
        qty=Decimal(1),
        limit_price_usd=Decimal(10),
        rating=Rating.BUY,
        status=status,
        created_at=START,
    )


@pytest.mark.parametrize("scheduler_on", [False, True])
async def test_queued_orders_are_listed_only_while_the_scheduler_runs(
    tmp_path: Path, scheduler_on: bool
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await h.store.add_queued_order(_queued("NVDA", QueuedOrderStatus.QUEUED))
        await h.store.add_queued_order(_queued("QQQ", QueuedOrderStatus.CANCELLED))
        sender = Recorder()
        await pusher(h, sender, scheduler_running=lambda: scheduler_on).conclude(
            "m-1", "finished"
        )
    plain = sender.sent[0].plain()  # type: ignore[union-attr]
    if scheduler_on:
        assert "Queued orders go out at the open: NVDA" in plain
        assert "QQQ" not in plain
    else:
        assert "Queued" not in plain


# --- through the runner ---


async def test_a_real_meeting_pushes_exactly_once(tmp_path: Path) -> None:
    review = AttendanceReview(summary="All done.", next_steps=["Recheck at noon"])
    async with meeting_harness(tmp_path) as h:
        sender = Recorder()
        push = pusher(h, sender)
        runner = runner_for(h, fake_llm(manager=[review], trader=[buy("NVDA")]))
        runner._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="by hand")
        await runner.wait(meeting_id)
        await runner.close()
    (message,) = sender.sent
    plain = message.plain()  # type: ignore[union-attr]
    assert plain.startswith("✅ Meeting result:")
    assert "All done." in plain
    assert "· Recheck at noon" in plain
    assert "Pre-market meeting" in plain


async def test_a_crash_and_resume_still_pushes_exactly_once(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        sender = Recorder()
        push = pusher(h, sender)
        first = runner_for(h, fake_llm(trader=[buy("NVDA"), SimulatedCrash()]))
        first._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        meeting_id = await first.start("premarket", ["NVDA", "SPY"], trigger="t")
        with pytest.raises(SimulatedCrash):
            await first.wait(meeting_id)
        assert sender.sent == []
        second = runner_for(h, fake_llm())
        second._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        assert await second.resume_unfinished() == [meeting_id]
        await second.wait(meeting_id)
        # Resuming again (a second restart) must not push again.
        third = runner_for(h, fake_llm())
        third._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        await third.resume_unfinished()
        await second.close()
    assert len(sender.sent) == 1


async def test_a_timed_out_meeting_without_a_close_says_it_did_not_finish(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        sender = Recorder()
        push = pusher(h, sender)
        runner = runner_for(h, FakeLlm(delay_s=0.05), meeting_timeout_s=1)
        runner._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        meeting_id = await runner.start(
            "premarket", ["NVDA", "SPY", "QQQ"], trigger="t"
        )
        await asyncio.wait_for(runner.wait(meeting_id), timeout=10)
        await runner.close()
    (message,) = sender.sent
    assert message.headline == "Meeting did not finish"  # type: ignore[union-attr]
    assert "time limit" in message.plain()  # type: ignore[union-attr]


async def test_an_abandoned_stale_meeting_pushes_once_as_interrupted(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        sender = Recorder()
        push = pusher(h, sender)
        first = runner_for(h, fake_llm(manager=[SimulatedCrash()]))
        meeting_id = await first.start("premarket", ["NVDA"], trigger="t")
        with pytest.raises(SimulatedCrash):
            await first.wait(meeting_id)
        h.clock.advance(timedelta(hours=1).total_seconds())
        second = runner_for(h, fake_llm())
        second._on_finished = push.conclude  # pyright: ignore[reportPrivateUsage]
        await second.resume_unfinished()
        await second.resume_unfinished()
        await second.close()
    (message,) = sender.sent
    assert message.headline == "Meeting did not finish"  # type: ignore[union-attr]
    assert "Interrupted" in message.plain()  # type: ignore[union-attr]


async def test_a_failing_hook_does_not_change_the_meeting_status(
    tmp_path: Path,
) -> None:
    async def broken(meeting_id: str, outcome: str) -> None:
        raise RuntimeError("hook bug")

    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        runner._on_finished = broken  # pyright: ignore[reportPrivateUsage]
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="t")
        await runner.wait(meeting_id)
        record = await h.store.get_meeting(meeting_id)
        await runner.close()
    assert record is not None
    assert record.status is MeetingStatus.FINISHED


async def test_absences_show_who_why_and_what_to_do_without_raw_error_text(
    tmp_path: Path,
) -> None:
    stored = {
        **CONCLUSION,
        "absences": [
            {
                "role": "news_analyst",
                "symbol": "NVDA",
                "code": "timeout",
                "attempts": 2,
            },
            {"role": "trader", "symbol": "NVDA", "code": "auth", "attempts": 1},
        ],
    }
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", stored, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    text = message.plain()
    assert (
        "Absent\nnews_analyst: timed out (failed after 2 tries)\n"
        "trader: key rejected or missing"
    ) in text
    assert "Check the provider's key in .env." in text


async def test_no_absences_means_no_absent_section(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert "Absent" not in message.plain()


async def test_an_old_conclusion_without_absences_still_loads(tmp_path: Path) -> None:
    from meeting.conclusion import Conclusion

    assert Conclusion.model_validate(CONCLUSION).absences == []


async def test_a_backup_model_is_named_in_the_push(tmp_path: Path) -> None:
    stored = {
        **CONCLUSION,
        "switches": [
            {"role": "news_analyst", "model": "deepseek-flash"},
            {"role": "trader", "model": "deepseek-flash"},
        ],
    }
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", stored, START)
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert (
        "Backup model used\nnews_analyst, trader ran on deepseek-flash"
        in message.plain()
    )


def _status(symbol: str | None, *items: tuple[str, str, str]) -> dict[str, object]:
    return {
        "scope": "meeting" if symbol is None else "symbol",
        "symbol": symbol,
        "items": [
            {"source": source, "state": state, "detail": detail}
            for source, state, detail in items
        ],
    }


async def _record_status(
    h: Harness, content: dict[str, object], key: str, symbol: str | None
) -> None:
    await h.events.append(
        "m-1", SYSTEM, EventType.DATA_STATUS, content, symbol=symbol, key=key
    )


async def test_data_problems_are_listed_once_each(tmp_path: Path) -> None:
    breadth = ("breadth", "missing", "failed: raw broker text")
    bars = ("bars", "stale", "last daily bar 2026-12-12, expected 2026-12-15")
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await _record_status(h, _status(None, breadth), "a", None)
        await _record_status(
            h, _status("NVDA", bars, ("news", "note", "no headline")), "b", "NVDA"
        )
        await _record_status(h, _status("AMD", bars), "c", "AMD")
        # The same problem recorded again is listed once.
        await _record_status(h, _status("NVDA", bars), "d", "NVDA")
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    text = message.plain()
    assert text.count("Data problems") == 1
    assert text.count("breadth missing") == 1
    assert "raw broker text" not in text
    assert text.count("NVDA bars stale (") == 1
    assert "AMD bars stale (last daily bar 2026-12-12, expected 2026-12-15)" in text
    assert "no headline" not in text


async def test_data_problems_heading_and_words_in_english(tmp_path: Path) -> None:
    bars = ("bars", "stale", "last daily bar 2026-12-12, expected 2026-12-15")
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await _record_status(h, _status("NVDA", bars), "b", "NVDA")
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert (
        "Data problems\n"
        "NVDA bars stale (last daily bar 2026-12-12, expected 2026-12-15)"
    ) in message.plain()


async def test_no_data_problems_means_no_section(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        ok = ("bars", "ok", "last daily bar 2026-12-15")
        await _record_status(
            h, _status("NVDA", ok, ("news", "note", "none")), "b", "NVDA"
        )
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    (message,) = sender.sent
    assert isinstance(message, RichMessage)
    assert "Data problems" not in message.plain()
