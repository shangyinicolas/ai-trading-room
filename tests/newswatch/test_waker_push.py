"""The news push: one message, sent after the manager's check so its wording is
true, never skipped, with held symbols only by name."""

import asyncio
from pathlib import Path

import pytest

from meeting.news_check import NewsCheckVerdict
from newswatch.models import AlertAction, Category
from notify.models import Notice, NoticeKind, RichMessage
from tests.newswatch.helpers import make_item
from tests.newswatch.test_waker import (
    STORY,
    Checker,
    Rig,
    Sender,
    rig,
    saved,
    verdict,
)


class LoggedSender(Sender):
    def __init__(self, log: list[str]) -> None:
        super().__init__()
        self.log = log

    async def send(self, notice: Notice | RichMessage) -> bool:
        self.log.append("push")
        return await super().send(notice)


class LoggedChecker(Checker):
    def __init__(self, log: list[str]) -> None:
        super().__init__()
        self.log = log

    async def news_check(self, material: list[str]) -> NewsCheckVerdict:
        self.log.append("check")
        return await super().news_check(material)


class SlowChecker(Checker):
    def __init__(self, delay_s: float) -> None:
        super().__init__()
        self.delay_s = delay_s

    async def news_check(self, material: list[str]) -> NewsCheckVerdict:
        await asyncio.sleep(self.delay_s)
        return await super().news_check(material)


def only(r: Rig) -> RichMessage:
    (message,) = r.sender.notices
    assert isinstance(message, RichMessage)
    return message


def rich(r: Rig, index: int) -> RichMessage:
    message = r.sender.notices[index]
    assert isinstance(message, RichMessage)
    return message


async def test_the_push_goes_out_after_the_check_and_says_a_meeting_is_coming(
    tmp_path: Path,
) -> None:
    log: list[str] = []
    async with rig(tmp_path, sender=LoggedSender(log), checker=LoggedChecker(log)) as r:
        item = await saved(r, make_item(STORY, source="alpaca"))
        alert = await r.waker.consider(item, verdict())
        text = only(r).plain()
    assert alert is not None
    assert alert.action is AlertAction.MEETING
    assert log == ["check", "push"]
    assert "A meeting is about to start" in text
    assert "Wake 1 today · 5 left" in text


async def test_when_the_manager_declines_it_says_noted_for_the_next_meeting(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, checker=Checker(escalate=False)) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        waiting = await r.briefing.peek()
        text = only(r).plain()
    assert alert is not None
    assert alert.action is AlertAction.NOTIFIED
    assert "noted for the next meeting" in text
    assert "about to start" not in text
    assert len(waiting) == 1


async def test_a_failing_check_still_pushes_with_an_honest_line(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, checker=Checker(error=RuntimeError("down"))) as r:
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict())
        text = only(r).plain()
    assert "noted for the next meeting" in text
    assert "about to start" not in text
    assert r.starter.started == []


async def test_without_a_queue_the_line_says_no_meeting_was_started(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path, checker=Checker(escalate=False)) as r:
        r.waker._briefing = None  # pyright: ignore[reportPrivateUsage]
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict())
        text = only(r).plain()
    assert "No meeting was started this time" in text
    assert "noted for the next meeting" not in text


async def test_a_slow_check_does_not_hold_the_push_back(tmp_path: Path) -> None:
    async with rig(tmp_path, checker=SlowChecker(0.5), push_wait_s=0.1) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
        text = only(r).plain()
    assert alert is not None
    assert alert.action is AlertAction.MEETING
    assert "Deciding whether to hold a meeting" in text
    assert "about to start" not in text
    assert len(r.sender.notices) == 1
    assert len(r.starter.started) == 1


async def test_a_fast_check_is_waited_for(tmp_path: Path) -> None:
    async with rig(tmp_path, checker=SlowChecker(0.05), push_wait_s=5) as r:
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict())
        text = only(r).plain()
    assert "A meeting is about to start" in text


async def test_a_failing_sender_never_blocks_the_meeting(tmp_path: Path) -> None:
    async with rig(tmp_path, sender=Sender(fail=True)) as r:
        item = await saved(r, make_item(STORY))
        alert = await r.waker.consider(item, verdict())
    assert alert is not None
    assert alert.action is AlertAction.MEETING


async def test_the_second_wake_of_the_day_is_counted(tmp_path: Path) -> None:
    async with rig(tmp_path, cooldown_minutes=0) as r:
        first = await saved(r, make_item(STORY))
        second = await saved(r, make_item("Bolt Corp halts all production", source="x"))
        await r.waker.consider(first, verdict())
        await r.waker.consider(second, verdict())
        text = rich(r, 1).plain()
    assert "Wake 2 today · 4 left" in text


async def test_a_blocked_item_sends_no_push(tmp_path: Path) -> None:
    async with rig(tmp_path, cooldown_minutes=60) as r:
        first = await saved(r, make_item(STORY))
        second = await saved(r, make_item("Bolt Corp halts all production", source="x"))
        await r.waker.consider(first, verdict())
        await r.waker.consider(second, verdict())
    assert len(r.sender.notices) == 1


async def test_the_model_title_reason_and_held_symbols_appear_by_name_only(
    tmp_path: Path,
) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY, symbols=("ACME", "BOLT")))
        await r.waker.consider(
            item,
            verdict(
                headline_local="Acme recalls its flagship line",
                reason="The recall may hurt next quarter.",
                affected_symbols=("ACME", "SPY"),
            ),
        )
        message = only(r)
    plain = message.plain()
    assert message.headline == "Acme recalls its flagship line"
    assert "The recall may hurt next quarter." in plain
    assert "Touches your holdings: ACME." in plain
    # The news's own tickers are listed on their own line; the sentence
    # about your holdings still names only the ones you hold.
    assert "Related: ACME BOLT SPY" in plain
    assert "holdings: ACME, BOLT" not in plain
    assert "holdings: ACME, SPY" not in plain


async def test_the_template_wording(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY, source="alpaca"))
        await r.waker.consider(item, verdict(reason="The recall may hurt sales."))
        plain = only(r).plain()
    assert "Why this woke you" in plain
    assert "A meeting is about to start" in plain
    assert "Alpaca news · just now" in plain


async def test_hostile_headlines_are_escaped_in_the_html(tmp_path: Path) -> None:
    hostile = "<script>alert(1)</script> AT&T \U0001f680 " + "x" * 280
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(hostile[:300]))
        await r.waker.consider(
            item, verdict(headline_local="<b>x</b> & <i>y</i>", reason="a < b & c")
        )
        html = only(r).html()
    assert "<script>" not in html
    assert "<b>x</b>" not in html
    assert "&lt;b&gt;x&lt;/b&gt; &amp; &lt;i&gt;y&lt;/i&gt;" in html
    assert "a &lt; b &amp; c" in html


async def test_the_push_has_no_quantities_or_money(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY))
        await r.waker.consider(item, verdict(affected_symbols=("ACME",)))
        plain = only(r).plain()
    for word in ("shares", "USD", "$", "cost", "equity", "cash", "profit", "account"):
        assert word not in plain


async def test_a_formatting_bug_sends_the_old_plain_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> RichMessage:
        raise ValueError("bug")

    monkeypatch.setattr("newswatch.waker.render_news_wake", boom)
    async with rig(tmp_path) as r:
        item = await saved(r, make_item(STORY, source="alpaca"))
        await r.waker.consider(item, verdict())
    (notice,) = r.sender.notices
    assert isinstance(notice, Notice)
    assert notice.kind is NoticeKind.NEWS
    assert notice.title == f"News: {STORY}"
    assert notice.detail == "Source: alpaca"


async def test_calendar_heads_up_is_calendar_style(tmp_path: Path) -> None:
    async with rig(tmp_path) as r:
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
        alert = await r.waker.consider(
            calendar, verdict(score=8, reason="Inflation moves rate expectations.")
        )
        message = only(r)
    assert alert is not None
    assert alert.action is AlertAction.HEADS_UP
    assert message.emoji == "\U0001f5d3"
    plain = message.plain()
    assert "BLS · scheduled event" in plain
    assert "Why you are reminded" in plain
    assert "🔵 A reminder only" in plain
    assert "No meeting will be started." in plain
    assert "woke" not in plain
    assert r.checker.materials == []
