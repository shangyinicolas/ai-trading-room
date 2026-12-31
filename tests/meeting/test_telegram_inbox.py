"""Your Telegram replies: only the owner is heard, a message finds its meeting,
answers come back as replies, and nothing here can crash the backend."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from core.clock import FixedClock
from meeting.events import EventLog, EventType
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from meeting.telegram_inbox import MAX_TEXT, OFFSET_KEY, TelegramListener
from notify.settings import NotifyPrefs, TelegramInbound

NOW = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
OWNER = "4242"
SETTINGS = TelegramInbound.model_construct(
    enabled=True,
    window_hours=12,
    reply_timeout_s=1,
    max_per_hour=20,
    poll_timeout_s=30,
)


class FakeApi:
    def __init__(self) -> None:
        self.updates: list[list[dict[str, Any]]] = []
        self.offsets: list[int | None] = []
        self.sent: list[dict[str, Any]] = []
        self.answered: list[tuple[str, str]] = []
        self.fail_send = False

    async def get_updates(
        self, offset: int | None, timeout_s: int
    ) -> list[dict[str, Any]]:
        self.offsets.append(offset)
        return self.updates.pop(0) if self.updates else []

    async def send_text(
        self,
        text: str,
        *,
        reply_to: int | None = None,
        buttons: list[tuple[str, str]] | None = None,
    ) -> int | None:
        if self.fail_send:
            raise RuntimeError("telegram down")
        self.sent.append({"text": text, "reply_to": reply_to, "buttons": buttons})
        return 900 + len(self.sent)

    async def answer_callback(self, callback_id: str, text: str) -> None:
        self.answered.append((callback_id, text))


class FakeRunner:
    """Records what it was given; each reply is an event pointing at the message."""

    def __init__(self, events: EventLog) -> None:
        self.events = events
        self.posted: list[tuple[str, str, str | None]] = []
        self.confirmations: list[tuple[str, int, bool]] = []
        self.confirm_result = True
        self.answers: list[tuple[str, EventType, dict[str, Any]]] = []
        self.missing = False

    async def post_message(
        self, meeting_id: str, text: str, via: str | None = None
    ) -> int | None:
        if self.missing:
            raise KeyError(meeting_id)
        self.posted.append((meeting_id, text, via))
        seq = (
            await self.events.append(
                meeting_id, "user", EventType.USER_MESSAGE, {"text": text}
            )
        ).seq
        for sender, kind, content in self.answers:
            await self.events.append(meeting_id, sender, kind, content, parent_seq=seq)
        return seq

    async def post_confirmation(
        self, meeting_id: str, source_seq: int, *, accept: bool
    ) -> bool:
        self.confirmations.append((meeting_id, source_seq, accept))
        return self.confirm_result


class Rig:
    def __init__(self, store: MeetingStore, events: EventLog) -> None:
        self.store = store
        self.events = events
        self.clock = FixedClock(NOW)
        self.api = FakeApi()
        self.runner = FakeRunner(events)
        self.prefs = NotifyPrefs()
        self.coach_calls: list[str] = []
        self.coach_answer: tuple[str, str] | None = None
        self.decisions: list[tuple[int, bool]] = []
        self.decision_key = "approved"
        self.listener = TelegramListener(
            api=self.api,
            runner=self.runner,
            store=store,
            events=events,
            settings=lambda: SETTINGS,
            prefs=self.prefs,
            clock=self.clock,
            role_names=lambda: {"trader": "Trader"},
            owner_chat_id=OWNER,
            quiet_s=0.05,
            coach=self._coach,
            decide=self._decide,
        )

    async def _coach(self, text: str) -> tuple[str, str] | None:
        self.coach_calls.append(text)
        return self.coach_answer

    async def _decide(self, proposal_id: int, accepting: bool) -> str:
        self.decisions.append((proposal_id, accepting))
        return self.decision_key

    async def press(self, data: str, *, chat: str = OWNER) -> None:
        callback = {
            "id": "cb1",
            "from": {"id": int(chat)},
            "message": {"chat": {"id": int(chat), "type": "private"}},
            "data": data,
        }
        await self.listener.handle(
            {"update_id": 2, "callback_query": callback}, SETTINGS
        )

    async def meeting(
        self,
        meeting_id: str = "m-1",
        *,
        status: MeetingStatus = MeetingStatus.FINISHED,
        age: timedelta = timedelta(hours=1),
    ) -> None:
        started = NOW - age
        await self.store.create_meeting(
            MeetingRecord(
                meeting_id=meeting_id,
                kind="news",
                trigger="test",
                symbols=("NVDA",),
                status=MeetingStatus.RUNNING,
                started_at=started,
                ended_at=None,
            )
        )
        if status is not MeetingStatus.RUNNING:
            await self.store.set_meeting_status(
                meeting_id, status, started + timedelta(minutes=5)
            )

    async def send(
        self,
        text: str,
        *,
        message_id: int = 7,
        chat: str = OWNER,
        kind: str = "private",
        reply_to: int | None = None,
        sender: str | None = None,
    ) -> None:
        message: dict[str, Any] = {
            "message_id": message_id,
            "chat": {"id": int(chat), "type": kind},
            "from": {"id": int(sender or chat)},
            "text": text,
        }
        if reply_to is not None:
            message["reply_to_message"] = {"message_id": reply_to}
        await self.listener.handle({"update_id": 1, "message": message}, SETTINGS)
        await self.listener.wait_idle()

    def texts(self) -> list[str]:
        return [item["text"] for item in self.api.sent]


@pytest.fixture
async def rig(tmp_path: Path) -> AsyncIterator[Rig]:
    store = await MeetingStore.open(tmp_path / "meetings.db")
    try:
        yield Rig(store, EventLog(store, FixedClock(NOW)))
    finally:
        await store.close()


async def test_only_the_owners_private_chat_is_heard(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    await rig.send("hello", chat="999")
    await rig.send("hello", kind="group")
    await rig.send("hello", sender="999")
    assert rig.runner.posted == []
    assert rig.api.sent == []
    assert rig.listener.strangers == 3


async def test_with_no_meeting_the_reply_says_so_and_nothing_is_asked(
    rig: Rig,
) -> None:
    await rig.send("what now?", message_id=11)
    assert rig.runner.posted == []
    assert rig.api.sent[0]["reply_to"] == 11
    assert "No meeting to reply to" in rig.texts()[0]


async def test_a_reply_to_a_push_goes_to_that_meeting(rig: Rig) -> None:
    await rig.meeting("m-old", age=timedelta(hours=3))
    await rig.meeting("m-new", status=MeetingStatus.RUNNING)
    await rig.store.record_push_message(555, "m-old", NOW)
    await rig.send("@trader why?", reply_to=555)
    assert rig.runner.posted == [("m-old", "@trader why?", "telegram")]


async def test_a_plain_message_goes_to_the_running_meeting_first(rig: Rig) -> None:
    await rig.meeting("m-done", age=timedelta(hours=1))
    await rig.meeting("m-live", status=MeetingStatus.RUNNING, age=timedelta(hours=2))
    await rig.send("hold on")
    assert rig.runner.posted[0][0] == "m-live"


async def test_a_plain_message_goes_to_a_recent_finished_meeting(rig: Rig) -> None:
    await rig.meeting("m-done", age=timedelta(hours=2))
    await rig.send("hold on")
    assert rig.runner.posted[0][0] == "m-done"


async def test_a_meeting_older_than_the_window_is_not_used(rig: Rig) -> None:
    await rig.meeting("m-old", age=timedelta(hours=30))
    await rig.send("hold on")
    assert rig.runner.posted == []
    assert "No meeting to reply to" in rig.texts()[0]


async def test_an_unknown_pushed_message_falls_back_to_the_newest(rig: Rig) -> None:
    await rig.meeting("m-done", age=timedelta(hours=1))
    await rig.send("hi", reply_to=12345)
    assert rig.runner.posted[0][0] == "m-done"


async def test_the_answer_comes_back_as_a_reply_with_the_roles_name(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.answers = [("trader", EventType.SPEECH, {"text": "I would hold."})]
    await rig.send("@trader why?", message_id=31)
    assert rig.texts() == ["Trader: I would hold."]
    assert rig.api.sent[0]["reply_to"] == 31


async def test_a_sentence_about_the_account_is_dropped_from_an_answer(
    rig: Rig,
) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.answers = [
        ("trader", EventType.SPEECH, {"text": "Hold NVDA. Cash is 12,000 USD."})
    ]
    await rig.send("why?")
    assert rig.texts() == ["Trader: Hold NVDA."]


async def test_an_answer_that_is_only_account_talk_is_not_sent(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.answers = [("trader", EventType.SPEECH, {"text": "Equity is 5."})]
    await rig.send("why?")
    assert all("Equity" not in text for text in rig.texts())
    assert "Still working" in rig.texts()[0]


async def test_no_answer_in_time_says_it_is_still_working(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    await rig.send("anyone there?")
    assert "Still working" in rig.texts()[0]


async def test_a_message_that_cannot_be_posted_gets_a_fixed_reply(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.missing = True
    await rig.send("hello")
    assert "No meeting to reply to" in rig.texts()[0]


async def test_the_hourly_cap_refuses_without_asking_the_meeting(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    capped = TelegramInbound.model_construct(
        enabled=True,
        window_hours=12,
        reply_timeout_s=1,
        max_per_hour=2,
        poll_timeout_s=30,
    )
    for n in range(3):
        message = {
            "message_id": 20 + n,
            "chat": {"id": int(OWNER), "type": "private"},
            "from": {"id": int(OWNER)},
            "text": "hi",
        }
        await rig.listener.handle({"update_id": n, "message": message}, capped)
        await rig.listener.wait_idle()
    assert len(rig.runner.posted) == 2
    assert "Too many messages" in rig.texts()[-1]
    rig.clock.set(NOW + timedelta(hours=1, minutes=1))
    message = {
        "message_id": 40,
        "chat": {"id": int(OWNER), "type": "private"},
        "from": {"id": int(OWNER)},
        "text": "again",
    }
    await rig.listener.handle({"update_id": 9, "message": message}, capped)
    await rig.listener.wait_idle()
    assert len(rig.runner.posted) == 3


async def test_a_long_message_is_cut_and_the_owner_told(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    await rig.send("x" * (MAX_TEXT + 100))
    assert len(rig.runner.posted[0][1]) == MAX_TEXT
    assert "too long" in rig.texts()[0]


async def test_a_change_to_confirm_comes_with_two_buttons(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.answers = [
        (
            "manager",
            EventType.MODIFICATION,
            {"proposed": {"symbol": "NVDA", "field": "rating", "value": "sell"}},
        )
    ]
    await rig.send("sell NVDA")
    sent = rig.api.sent[0]
    assert "change NVDA rating to sell" in sent["text"]
    labels = [label for label, _ in sent["buttons"]]
    assert labels == ["Confirm", "Dismiss"]
    assert all(len(data.encode()) <= 64 for _, data in sent["buttons"])


async def test_an_applied_change_and_a_cancelled_order_are_told_plainly(
    rig: Rig,
) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.runner.answers = [
        (
            "manager",
            EventType.MODIFICATION,
            {
                "applied": {"symbol": "NVDA", "field": "cancel", "value": ""},
                "cancelled_queued": ["q1"],
            },
        )
    ]
    await rig.send("cancel NVDA")
    assert rig.texts() == ["Cancelled the queued NVDA order."]


async def test_a_button_press_confirms_and_a_lapsed_one_says_so(rig: Rig) -> None:
    def press(data: str, sender: int = int(OWNER)) -> dict[str, Any]:
        return {
            "update_id": 5,
            "callback_query": {
                "id": "cb1",
                "data": data,
                "from": {"id": sender},
                "message": {"chat": {"id": int(OWNER), "type": "private"}},
            },
        }

    await rig.listener.handle(press("c|m-1|8|y"), SETTINGS)
    assert rig.runner.confirmations == [("m-1", 8, True)]
    assert rig.api.answered == [("cb1", "Confirmed.")]
    rig.runner.confirm_result = False
    await rig.listener.handle(press("c|m-1|8|n"), SETTINGS)
    assert "has ended" in rig.api.answered[-1][1]
    await rig.listener.handle(press("garbage"), SETTINGS)
    assert "no longer valid" in rig.api.answered[-1][1]
    await rig.listener.handle(press("c|m-1|8|y", sender=999), SETTINGS)
    assert len(rig.runner.confirmations) == 2
    assert rig.listener.strangers == 1


async def test_the_offset_is_saved_so_a_restart_does_not_replay(rig: Rig) -> None:
    rig.api.updates = [[{"update_id": 10}, {"update_id": 11}], []]
    assert await rig.listener.poll_once(SETTINGS) == 2
    assert await rig.store.telegram_state(OFFSET_KEY) == "12"
    await rig.listener.poll_once(SETTINGS)
    assert rig.api.offsets == [None, 12]


async def test_a_failing_telegram_never_breaks_a_reply(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    rig.api.fail_send = True
    rig.runner.answers = [("trader", EventType.SPEECH, {"text": "Hold."})]
    await rig.send("why?")
    assert rig.api.sent == []


async def test_the_loop_backs_off_after_an_error_and_stays_alive(rig: Rig) -> None:
    waits: list[float] = []

    class Stop(Exception):
        pass

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise asyncio.CancelledError

    async def broken(offset: int | None, timeout_s: int) -> list[dict[str, Any]]:
        raise RuntimeError("network")

    rig.api.get_updates = broken  # type: ignore[method-assign]
    rig.listener._sleep = sleep  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(asyncio.CancelledError):
        await rig.listener.run()
    assert waits == [5.0, 10.0, 20.0]


async def test_while_off_the_loop_does_not_poll(rig: Rig) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        raise asyncio.CancelledError

    rig.listener._settings = lambda: TelegramInbound()  # pyright: ignore[reportPrivateUsage]
    rig.listener._sleep = sleep  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(asyncio.CancelledError):
        await rig.listener.run()
    assert rig.api.offsets == []
    assert waits == [5]


async def test_a_message_to_the_coach_needs_no_meeting(rig: Rig) -> None:
    rig.coach_answer = ("coach_started", "")
    await rig.send("@coach make trader calmer", message_id=21)
    assert rig.coach_calls == ["@coach make trader calmer"]
    assert rig.runner.posted == []
    assert rig.api.sent[0]["reply_to"] == 21
    assert "The coach has it" in rig.texts()[0]


async def test_a_coach_refusal_is_told_with_its_reason(rig: Rig) -> None:
    rig.coach_answer = ("coach_unavailable", "no coach role")
    await rig.send("@coach do it")
    assert rig.texts() == ["The coach cannot run right now: no coach role"]


async def test_a_message_for_someone_else_goes_on_to_the_meeting(rig: Rig) -> None:
    await rig.meeting(status=MeetingStatus.RUNNING)
    await rig.send("@trader why?")
    assert rig.coach_calls == ["@trader why?"]
    assert rig.runner.posted == [("m-1", "@trader why?", "telegram")]


async def test_a_failing_coach_request_does_not_crash_the_listener(rig: Rig) -> None:
    async def boom(text: str) -> tuple[str, str] | None:
        raise RuntimeError("down")

    rig.listener._coach = boom  # pyright: ignore[reportPrivateUsage]
    await rig.send("@coach hi")
    assert "cannot run" in rig.texts()[0]


async def test_a_stranger_cannot_reach_the_coach_or_approve(rig: Rig) -> None:
    rig.coach_answer = ("coach_started", "")
    await rig.send("@coach hi", chat="999")
    await rig.press("p|3|y", chat="999")
    assert rig.coach_calls == []
    assert rig.decisions == []
    assert rig.api.answered == []


async def test_the_proposal_buttons_approve_and_reject(rig: Rig) -> None:
    await rig.press("p|3|y")
    rig.decision_key = "rejected"
    await rig.press("p|4|n")
    assert rig.decisions == [(3, True), (4, False)]
    assert [text for _, text in rig.api.answered] == ["Approved.", "Rejected."]


async def test_an_already_decided_proposal_is_told_so(rig: Rig) -> None:
    rig.decision_key = "decided"
    await rig.press("p|3|y")
    assert "already handled" in rig.api.answered[0][1]


async def test_a_mangled_proposal_button_is_stale(rig: Rig) -> None:
    await rig.press("p|x|y")
    assert rig.decisions == []
    assert rig.api.answered
