"""Reflections, lessons and proposals in the store."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from meeting.store import MeetingStore, NewProposal
from reflection.rules import LessonPlan

AT = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


def _proposal(role_id: str = "news_analyst", kind: str = "prompt") -> NewProposal:
    return NewProposal(
        kind=kind,
        role_id=role_id,
        payload={"prompt_text": "new"},
        reason="because",
        base_fingerprint="abc",
    )


async def _done(store: MeetingStore, plan: LessonPlan, **kwargs: object) -> int:
    reflection_id = await store.start_reflection("manual", AT)
    assert reflection_id is not None
    await store.finish_reflection(
        reflection_id,
        status="done",
        at=AT,
        plan=plan,
        **kwargs,  # type: ignore[arg-type]
    )
    return reflection_id


async def test_only_one_running(store: MeetingStore) -> None:
    first = await store.start_reflection("manual", AT)
    assert first is not None
    assert await store.start_reflection("schedule", AT) is None
    await store.finish_reflection(first, status="no_material", at=AT)
    assert await store.start_reflection("manual", AT) is not None


async def test_finish_applies_plan_atomically(store: MeetingStore) -> None:
    await _done(
        store, LessonPlan(add=[("news_analyst", "one"), ("news_analyst", "two")])
    )
    lessons = await store.active_lessons()
    assert [lesson.text for lesson in lessons] == ["one", "two"]
    first, second = lessons
    reflection_id = await _done(
        store,
        LessonPlan(
            add=[("trader", "three")],
            replace=[(first.lesson_id, "one better")],
            remove=[second.lesson_id],
        ),
        proposals=[_proposal()],
        headline="aha",
        notes=["dropped one"],
    )
    texts = sorted(lesson.text for lesson in await store.active_lessons())
    assert texts == ["one better", "three"]
    records = await store.reflections()
    latest = records[0]
    assert latest.reflection_id == reflection_id
    assert latest.headline == "aha"
    assert latest.notes == ["dropped one"]
    assert [p.status for p in latest.proposals] == ["pending"]
    actions = sorted(change["action"] for change in latest.lesson_changes)
    assert actions == ["add", "remove", "replace"]
    assert await store.pending_proposal_count() == 1


async def test_finish_failure_keeps_lessons(
    store: MeetingStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _done(store, LessonPlan(add=[("trader", "keep")]))
    reflection_id = await store.start_reflection("manual", AT)
    assert reflection_id is not None

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr("meeting.store._proposal_row", broken)
    with pytest.raises(RuntimeError):
        await store.finish_reflection(
            reflection_id,
            status="done",
            at=AT,
            plan=LessonPlan(add=[("trader", "lost")]),
            proposals=[_proposal()],
        )
    assert [lesson.text for lesson in await store.active_lessons()] == ["keep"]
    assert await store.pending_proposal_count() == 0


async def test_new_proposal_stales_older(store: MeetingStore) -> None:
    await _done(store, LessonPlan(), proposals=[_proposal()])
    await _done(store, LessonPlan(), proposals=[_proposal(), _proposal("trader")])
    statuses = [
        (p.role_id, p.status)
        for record in reversed(await store.reflections())
        for p in record.proposals
    ]
    assert statuses == [
        ("news_analyst", "stale"),
        ("news_analyst", "pending"),
        ("trader", "pending"),
    ]


async def test_confirm_and_expire(store: MeetingStore) -> None:
    await _done(store, LessonPlan(add=[("trader", "a"), ("trader", "b")]))
    a, b = await store.active_lessons()
    later = AT + timedelta(days=3)
    reflection_id = await store.start_reflection("manual", later)
    assert reflection_id is not None
    await store.finish_reflection(
        reflection_id,
        status="done",
        at=later,
        plan=LessonPlan(confirm=[a.lesson_id]),
        expire=[b.lesson_id],
    )
    lessons = await store.active_lessons()
    assert [(lesson.text, lesson.confirmed_at) for lesson in lessons] == [("a", later)]


async def test_fail_running(store: MeetingStore) -> None:
    await store.start_reflection("manual", AT)
    assert await store.fail_running_reflections("backend restarted", AT) == 1
    record = (await store.reflections())[0]
    assert record.status == "failed"
    assert record.error == "backend restarted"


async def test_proposal_status_and_lesson_removal(store: MeetingStore) -> None:
    await _done(store, LessonPlan(add=[("trader", "x")]), proposals=[_proposal()])
    proposal = (await store.reflections())[0].proposals[0]
    await store.set_proposal_status(proposal.proposal_id, "accepted", None, AT)
    updated = await store.proposal(proposal.proposal_id)
    assert updated is not None
    assert updated.status == "accepted"
    lesson = (await store.active_lessons())[0]
    assert await store.remove_lesson(lesson.lesson_id, AT) is True
    assert await store.remove_lesson(lesson.lesson_id, AT) is False
    assert await store.active_lessons() == []


async def test_cost_by_role(store: MeetingStore) -> None:
    for role_id, cost in (("trader", "0.10"), ("trader", "0.05"), ("coach", "0.20")):
        await store.record_llm_usage(
            meeting_id="m-1",
            role_id=role_id,
            model="claude-haiku-5-5",
            input_tokens=1,
            output_tokens=1,
            cache_read_tokens=0,
            cost_usd=Decimal(cost),
            cost_aud=Decimal(cost),
            at=AT,
        )
    costs = await store.llm_cost_by_role_since(AT - timedelta(days=1))
    assert costs == {"trader": Decimal("0.15"), "coach": Decimal("0.20")}
    assert await store.llm_cost_by_role_since(AT + timedelta(days=1)) == {}


async def test_symbol_lessons_stay_apart_from_role_lessons(
    store: MeetingStore,
) -> None:
    await _done(
        store,
        LessonPlan(
            add=[("trader", "role lesson")], symbol_add=[("NVDA", "stock lesson")]
        ),
    )
    assert [lesson.text for lesson in await store.active_lessons()] == ["role lesson"]
    assert await store.active_symbol_lessons() == {"NVDA": ("stock lesson",)}
    (row,) = await store.active_symbol_lesson_rows()
    assert row.symbol == "NVDA"
    record = (await store.reflections())[0]
    assert {(c["action"], c["symbol"]) for c in record.lesson_changes} == {
        ("add", None),
        ("add", "NVDA"),
    }


async def test_symbol_lesson_replace_expire_and_remove(store: MeetingStore) -> None:
    await _done(
        store,
        LessonPlan(symbol_add=[("NVDA", "a"), ("NVDA", "b"), ("AMD", "c")]),
    )
    a, b, c = await store.active_symbol_lesson_rows()
    later = AT + timedelta(days=3)
    reflection_id = await store.start_reflection("manual", later)
    assert reflection_id is not None
    await store.finish_reflection(
        reflection_id,
        status="done",
        at=later,
        plan=LessonPlan(replace=[(a.lesson_id, "a2")], remove=[c.lesson_id]),
        expire=[b.lesson_id],
    )
    assert await store.active_symbol_lessons() == {"NVDA": ("a2",)}
    assert await store.active_lessons() == []
    assert await store.remove_lesson(
        (await store.active_symbol_lesson_rows())[0].lesson_id, later
    )
    assert await store.active_symbol_lessons() == {}
