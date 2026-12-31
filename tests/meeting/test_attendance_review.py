"""The manager reviews attendance at the close."""

from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from meeting.attendance_rules import AttendanceReview, Invitation
from meeting.events import EventType
from meeting.fake_llm import FakeLlm
from meeting.graph import build_meeting_graph, initial_state
from tests.meeting.harness import fake_llm, meeting_harness

REVIEW = AttendanceReview(
    summary="done",
    useful=["news_analyst", "ghost"],
    next_invites=["news_analyst", "trader", "ghost"],
    reason="earnings",
)


def _review_calls(llm: FakeLlm) -> int:
    return sum(
        1 for c in llm.calls if any("Review attendance" in m for m in c.messages)
    )


async def test_review_is_spoken_and_saved(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=[REVIEW])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        saved = await h.store.latest_attendance_review("premarket")
    closing = [
        e for e in events if e.type is EventType.SPEECH and e.sender == "manager"
    ][-1]
    assert closing.content["text"] == "done"
    assert saved is not None
    assert saved.meeting_id == "m-1"
    assert saved.review["next_invites"] == ["news_analyst"]
    assert saved.review["useful"] == ["news_analyst"]
    assert saved.review["reason"] == "earnings"


async def test_failed_review_falls_back_to_a_plain_close(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        script = ["Opening.", *[Invitation()] * 3, "Report.", "Followup."]
        llm = fake_llm(manager=[*script, RuntimeError("down")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        saved = await h.store.latest_attendance_review("premarket")
    assert saved is None
    manager_speech = [
        e for e in events if e.type is EventType.SPEECH and e.sender == "manager"
    ]
    assert manager_speech[-1].content["text"] != "Followup."


async def test_next_meeting_sees_the_suggestion(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.run(h.context("m-1", "premarket", fake_llm(manager=[REVIEW])), ["NVDA"])
        llm = fake_llm()
        await h.run(h.context("m-2", "premarket", llm), ["NVDA"])
    checkpoint = next(
        c for c in llm.calls if any("Bench ids: " in m for m in c.messages)
    )
    text = "\n".join(checkpoint.messages)
    assert "news_analyst" in text.split("Your last review suggested:")[1]
    assert "earnings" in text


async def test_rerun_reuses_the_recorded_close(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        await h.run(ctx, ["NVDA"])
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "f.db")) as saver:
            graph = build_meeting_graph(ctx).compile(checkpointer=saver)
            await graph.ainvoke(
                initial_state("m-1", ["NVDA"]), {"configurable": {"thread_id": "m-1"}}
            )
        reviews = await h.store.attendance_reviews("premarket")
    assert _review_calls(llm) == 1
    assert len(reviews) == 1
