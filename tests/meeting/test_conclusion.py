"""The conclusion the manager's close saves for the finished-meeting push."""

from datetime import UTC, datetime
from pathlib import Path

from meeting.attendance_rules import AttendanceReview
from meeting.conclusion import (
    MAX_STEPS,
    build_conclusion,
    clean_steps,
    symbol_outcomes,
)
from meeting.events import EventType
from tests.meeting.harness import buy, fake_llm, meeting_harness

AT = datetime(2026, 12, 1, tzinfo=UTC)


def test_steps_are_cleaned_capped_and_deduplicated() -> None:
    raw = ["- watch 900 ", "  ", "watch 900", "• second\nline", "x" * 500]
    raw += ["a", "b", "c"]
    steps = clean_steps(raw)
    assert steps[0] == "watch 900"
    assert steps[1] == "second line"
    assert len(steps[2]) == 120
    assert steps[2].endswith("…")
    assert len(steps) == MAX_STEPS


def test_outcomes_come_from_the_real_final_and_order() -> None:
    work = {
        "NVDA": {
            "final": {"symbol": "NVDA", "rating": "buy", "target_weight_pct": "0.12"},
            "order": {"status": "queued", "qty": "5"},
        },
        "QQQ": {"final": None, "order": {"status": "none"}},
        "SPY": {},
    }
    nvda, qqq, spy = symbol_outcomes(work)
    assert (nvda.symbol, nvda.rating, nvda.target_weight_pct, nvda.order_status) == (
        "NVDA",
        "buy",
        "0.12",
        "queued",
    )
    assert (qqq.rating, qqq.order_status) == (None, "none")
    assert (spy.rating, spy.order_status) == (None, None)
    assert not hasattr(nvda, "qty")


def test_build_conclusion_never_invents_a_summary() -> None:
    assert build_conclusion(None, [], {}).summary == ""
    assert build_conclusion("  done  ", ["a"], {}).next_steps == ["a"]


def test_the_review_schema_gains_next_steps_with_a_default() -> None:
    assert AttendanceReview(summary="s").next_steps == []
    old = AttendanceReview.model_validate({"summary": "s", "useful": ["x"]})
    assert old.next_steps == []


async def test_close_saves_the_decisions_and_the_models_next_steps(
    tmp_path: Path,
) -> None:
    review = AttendanceReview(
        summary="Hold NVDA; nothing to do.",
        next_steps=["Watch the 900 level", "- Watch the 900 level", "  "],
    )
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=[review], trader=[buy("NVDA")])
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        stored = await h.store.conclusion("m-1")
        saved = await h.store.latest_attendance_review("premarket")
    assert stored is not None
    assert stored["summary"] == "Hold NVDA; nothing to do."
    assert stored["next_steps"] == ["Watch the 900 level"]
    (nvda,) = stored["symbols"]
    assert nvda["symbol"] == "NVDA"
    assert nvda["rating"] is not None
    assert nvda["order_status"] is not None
    assert saved is not None
    assert saved.review["next_steps"] == ["Watch the 900 level"]


async def test_the_close_prompt_forbids_inventing_next_steps(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    prompt = next(m for c in llm.calls for m in c.messages if "Review attendance" in m)
    assert "next_steps" in prompt
    assert "actually discussed in this meeting" in prompt
    assert "Do not invent" in prompt


async def test_a_failed_review_still_saves_decisions_but_no_next_steps(
    tmp_path: Path,
) -> None:
    from meeting.attendance_rules import Invitation

    async with meeting_harness(tmp_path) as h:
        script = ["Opening.", *[Invitation()] * 3, "Report.", "Followup."]
        llm = fake_llm(manager=[*script, RuntimeError("down")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        stored = await h.store.conclusion("m-1")
    assert stored is not None
    assert stored["next_steps"] == []
    last = [e for e in events if e.type is EventType.SPEECH and e.sender == "manager"]
    assert stored["summary"] == last[-1].content["text"]
    assert stored["symbols"][0]["symbol"] == "NVDA"


async def test_the_conclusion_is_saved_once_and_the_first_one_stays(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_conclusion("m-9", {"summary": "first"}, AT)
        await h.store.save_conclusion("m-9", {"summary": "second"}, AT)
        stored = await h.store.conclusion("m-9")
        assert stored == {"summary": "first"}
        assert await h.store.conclusion("nope") is None


async def test_the_push_claim_succeeds_once_per_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        assert await h.store.claim_conclusion_push("m-1", "conclusion", AT)
        assert not await h.store.claim_conclusion_push("m-1", "conclusion", AT)
        assert not await h.store.claim_conclusion_push("m-1", "failed", AT)
        assert await h.store.claim_conclusion_push("m-2", "conclusion", AT)


async def test_migration_012_creates_the_tables_on_an_existing_database(
    tmp_path: Path,
) -> None:
    from meeting.store import MeetingStore

    path = tmp_path / "meetings.db"
    store = await MeetingStore.open(path)
    await store.close()
    again = await MeetingStore.open(path)  # a second open must not fail
    await again.save_conclusion("m", {"summary": "s"}, AT)
    assert await again.conclusion("m") == {"summary": "s"}
    await again.close()
