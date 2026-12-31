"""Each role's line in the finished-meeting push: its own last words, problem
roles first, nothing model-written but those words, and never a raise."""

from datetime import UTC, datetime
from pathlib import Path

from meeting.conclusion import Absence, Conclusion, Switch
from meeting.events import Event, EventType
from meeting.role_lines import build_role_lines
from notify.render import RoleLine, render_role_lines
from tests.meeting.harness import meeting_harness
from tests.meeting.test_conclusion_push import (
    CONCLUSION,
    START,
    Recorder,
    _meeting,
    pusher,
)

NOW = datetime(2026, 12, 10, 14, 0, tzinfo=UTC)
NAMES = {"news_analyst": "News Analyst", "trader": "Trader"}


def _event(seq: int, sender: str, type: EventType, **content: object) -> Event:
    return Event(
        meeting_id="m-1", seq=seq, at=NOW, sender=sender, type=type, content=content
    )


def _speech(seq: int, sender: str, text: str, symbol: str | None = None) -> Event:
    return Event(
        meeting_id="m-1",
        seq=seq,
        at=NOW,
        sender=sender,
        type=EventType.SPEECH,
        symbol=symbol,
        content={"text": text},
    )


def test_a_role_that_spoke_shows_its_last_words() -> None:
    events = [
        _speech(1, "trader", "First thought."),
        _speech(2, "news_analyst", "CPI is out."),
        _speech(3, "trader", "Buy a little."),
    ]
    lines = build_role_lines(events, Conclusion(), NAMES)
    assert [(x.role, x.text, x.state) for x in lines] == [
        ("trader", "Buy a little.", "ok"),
        ("news_analyst", "CPI is out.", "ok"),
    ]
    assert lines[0].name == "Trader"


def test_the_manager_execution_and_user_are_not_listed() -> None:
    events = [
        _speech(1, "manager", "Summary."),
        _speech(2, "execution", "Order placed."),
        _event(3, "user", EventType.USER_MESSAGE, text="hi"),
        _speech(4, "trader", "Hold."),
    ]
    assert [x.role for x in build_role_lines(events, Conclusion(), NAMES)] == ["trader"]


def test_a_role_that_never_spoke_and_is_absent_says_why() -> None:
    conclusion = Conclusion(absences=[Absence(role="news_analyst", code="auth")])
    lines = build_role_lines([_speech(1, "trader", "Hold.")], conclusion, NAMES)
    absent = next(x for x in lines if x.role == "news_analyst")
    assert (absent.state, absent.code) == ("absent", "auth")


def test_a_role_that_spoke_on_one_symbol_and_missed_another_still_shows() -> None:
    conclusion = Conclusion(absences=[Absence(role="trader", code="timeout")])
    lines = build_role_lines([_speech(1, "trader", "Hold.")], conclusion, NAMES)
    assert [(x.role, x.state) for x in lines] == [("trader", "ok")]


def test_a_backup_model_is_marked() -> None:
    conclusion = Conclusion(switches=[Switch(role="trader", model="gpt-x")])
    lines = build_role_lines([_speech(1, "trader", "Hold.")], conclusion, NAMES)
    assert lines[0].state == "backup"


def test_an_empty_speech_is_ignored_and_a_skipped_role_is_left_out() -> None:
    events = [_speech(1, "trader", "   "), _speech(2, "coach", "notes")]
    assert build_role_lines(events, Conclusion(), NAMES, skip={"coach"}) == []


def test_problem_roles_come_first_and_text_is_cut() -> None:
    lines = render_role_lines(
        [
            RoleLine("trader", "Trader", "ok", text="Hold it. " * 40),
            RoleLine("news_analyst", "News", "absent", code="timeout"),
            RoleLine("pm", "", "backup", text="No change."),
        ],
        chars=20,
    )
    assert lines[0] == "⚪ @news_analyst(News): absent, timed out"
    assert lines[1].startswith("🔄 @pm: No change.")
    assert lines[1].endswith("(backup model)")
    assert lines[2].startswith("🟢 @trader(Trader): ")
    assert len(lines[2]) < 45


def test_an_unknown_failure_code_reads_as_unknown() -> None:
    lines = render_role_lines(
        [RoleLine("trader", "", "absent", code="brand_new")], chars=60
    )
    assert lines == ["⚪ @trader: absent, failed for an unknown reason"]


async def test_the_push_lists_roles_and_the_reply_hint(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await h.events.append("m-1", "trader", EventType.SPEECH, {"text": "Hold."})
        sender = Recorder()
        both = pusher(h, sender, role_names=lambda: NAMES)
        both._prefs.telegram = both._prefs.telegram.model_copy(
            update={
                "inbound": both._prefs.telegram.inbound.model_copy(
                    update={"enabled": True}
                )
            }
        )
        await both.conclude("m-1", "finished")
    plain = sender.sent[0].plain()  # type: ignore[union-attr]
    assert plain.endswith(
        "Roles\n🟢 @trader(Trader): Hold.\n"
        "Reply to this message to ask, or name a role with @role."
    )


async def test_without_inbound_there_is_no_reply_hint(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await h.events.append("m-1", "trader", EventType.SPEECH, {"text": "Hold."})
        sender = Recorder()
        await pusher(h, sender).conclude("m-1", "finished")
    plain = sender.sent[0].plain()  # type: ignore[union-attr]
    assert "@trader" in plain
    assert "Reply to this message" not in plain


async def test_the_push_is_remembered_when_telegram_carried_it(
    tmp_path: Path,
) -> None:
    class Telegram(Recorder):
        async def deliver(self, notice: object) -> object:
            from notify.notifier import Delivery

            self.sent.append(notice)  # type: ignore[arg-type]
            return Delivery(True, 321)

    async with meeting_harness(tmp_path) as h:
        await _meeting(h.store)
        await h.store.save_conclusion("m-1", CONCLUSION, START)
        await pusher(h, Telegram()).conclude("m-1", "finished")
        assert await h.store.meeting_for_push_message(321) == "m-1"
        assert await h.store.meeting_for_push_message(1) is None


def test_each_role_names_the_symbol_its_last_words_are_about() -> None:
    events = [
        _speech(1, "trader", "Hold SPY.", "SPY"),
        _speech(2, "trader", "Hold RTX.", "RTX"),
        _speech(3, "news_analyst", "No news.", None),
    ]
    lines = build_role_lines(events, Conclusion(), NAMES)
    assert [(x.role, x.symbol) for x in lines] == [
        ("trader", "RTX"),
        ("news_analyst", ""),
    ]


def test_a_role_that_spoke_but_missed_a_symbol_lists_what_it_missed() -> None:
    conclusion = Conclusion(
        absences=[
            Absence(role="trader", symbol="RTX", code="no_data"),
            Absence(role="trader", symbol="VZ", code="no_data"),
            Absence(role="trader", symbol="RTX", code="no_data"),
            Absence(role="trader", code="timeout"),
        ]
    )
    lines = build_role_lines(
        [_speech(1, "trader", "Hold SPY.", "SPY")], conclusion, NAMES
    )
    assert (lines[0].state, lines[0].missing) == ("ok", ("RTX", "VZ"))


def test_markdown_the_model_wrote_does_not_reach_the_push() -> None:
    raw = "```\nAggressive view on RTX\n```\n**Verdict:** hold\n## Why\nToo early."
    [line] = build_role_lines([_speech(1, "trader", raw, "RTX")], Conclusion(), NAMES)
    for mark in ("`", "*", "#"):
        assert mark not in line.text
    assert "Aggressive view on RTX" in line.text
    assert "Verdict: hold" in line.text


def test_the_line_shows_the_symbol_and_what_the_role_missed() -> None:
    en = render_role_lines(
        [
            RoleLine(
                "trader", "", "ok", text="Hold.", symbol="SPY", missing=("RTX", "VZ")
            )
        ],
        chars=40,
    )
    assert en == ["🟡 @trader: [SPY] Hold. (absent on RTX, VZ)"]
    plain = render_role_lines([RoleLine("trader", "", "ok", text="Hold.")], chars=40)
    assert plain == ["🟢 @trader: Hold."]


def test_a_role_line_finishes_its_first_sentence_instead_of_cutting_a_clause() -> None:
    sentence = "The trend is not repaired and volume is thin, so no entry for now."
    [line] = render_role_lines(
        [RoleLine("trader", "", "ok", text=sentence + " There is more to say" * 20)],
        chars=len(sentence) - 6,
    )
    assert line == f"🟢 @trader: {sentence}"
