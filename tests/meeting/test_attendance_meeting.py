"""The manager calls bench roles in at checkpoints."""

from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from meeting.attendance_rules import Invitation
from meeting.config import AttendanceConfig
from meeting.events import Event, EventType
from meeting.fake_llm import FakeLlm
from meeting.graph import build_meeting_graph, initial_state
from meeting.inbox import Inbox, UserMessage
from tests.meeting.harness import fake_llm, meeting_harness

BENCH = {
    "fundamentals_analyst",
    "news_analyst",
    "sentiment_analyst",
    "bull_researcher",
    "bear_researcher",
    "aggressive_risk",
    "conservative_risk",
    "neutral_risk",
}


def _speakers(events: list[Event]) -> set[str]:
    return {e.sender for e in events if e.type is EventType.SPEECH}


def _invitations(events: list[Event]) -> list[Event]:
    return [e for e in events if e.type is EventType.INVITATION]


def _invitation_calls(llm: FakeLlm) -> int:
    calls = llm.calls
    return sum(1 for c in calls if any("Bench ids: " in m for m in c.messages))


async def test_default_fake_invites_everyone(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert _speakers(events) >= BENCH
    invitations = _invitations(events)
    assert [e.content["stage"] for e in invitations] == [
        "analysts",
        "debate",
        "risk_debate",
    ]
    assert all(e.sender == "manager" and not e.content["fallback"] for e in invitations)
    assert invitations[0].symbol == "NVDA"
    assert "technical_analyst" in invitations[0].content["attending"]


async def test_empty_invitations_leave_only_core(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=[Invitation(reason="quiet day")] * 3)
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert not BENCH & _speakers(events)
    assert {"technical_analyst", "research_manager"} <= _speakers(events)
    decisions = {e.sender for e in events if e.type is EventType.DECISION}
    assert {"trader", "portfolio_manager"} <= decisions
    skipped = [
        e for e in events if e.type is EventType.STATUS and e.content.get("skipped")
    ]
    assert {e.content["stage"] for e in skipped} == {"debate", "risk_debate"}
    assert _invitations(events)[0].content["reason"] == "quiet day"


async def test_failure_falls_back_to_the_last_review(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_attendance_review(
            "old", "premarket", {"next_invites": ["news_analyst"]}, h.clock.now()
        )
        llm = fake_llm(manager=["Opening.", *[RuntimeError("down")] * 3])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    speakers = _speakers(events)
    assert "news_analyst" in speakers
    assert not {"fundamentals_analyst", "bull_researcher"} & speakers
    assert all(e.content["fallback"] for e in _invitations(events))


async def test_failure_without_review_is_core_only(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=["Opening.", *[RuntimeError("down")] * 3])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert not BENCH & _speakers(events)


async def test_pins_attend(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.set_attendance_pins(
            "premarket", ["sentiment_analyst"], h.clock.now()
        )
        llm = fake_llm(manager=[Invitation()] * 3)
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert BENCH & _speakers(events) == {"sentiment_analyst"}


async def test_slow_checkpoint_falls_back_and_meeting_finishes(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(delay_s=1.5)
        lite = h.meetings.meetings["lite"].model_copy(update={"llm_timeout_s": 1})
        events = await h.run(h.context("m-1", "lite", llm, kind_config=lite), ["NVDA"])
    invitations = _invitations(events)
    assert invitations
    assert all(e.content["fallback"] for e in invitations)
    stages = {e.content.get("stage") for e in events if e.type is EventType.STATUS}
    assert "manager_close" in stages


async def test_rerun_reuses_the_recorded_invitation(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        await h.run(ctx, ["NVDA"])
        first = _invitation_calls(llm)
        # A crash after the fact: the same meeting runs again from a fresh
        # checkpoint, so every node re-runs and must reuse recorded events.
        async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "f.db")) as saver:
            graph = build_meeting_graph(ctx).compile(checkpointer=saver)
            await graph.ainvoke(
                initial_state("m-1", ["NVDA"]), {"configurable": {"thread_id": "m-1"}}
            )
    assert first == 3
    assert _invitation_calls(llm) == 3


async def test_dispatch_model_is_used(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm)
        ctx.attendance = AttendanceConfig(dispatch_model="claude-haiku-5-5")
        await h.run(ctx, ["NVDA"])
    models = {c.model for c in llm.calls if any("Bench ids: " in m for m in c.messages)}
    assert models == {"claude-haiku-5-5"}


async def test_manager_model_is_the_default(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        manager_model = h.roles.get("manager").model
        usage_roles = await h.store.llm_cost_totals("m-1")
    models = {c.model for c in llm.calls if any("Bench ids: " in m for m in c.messages)}
    assert models == {manager_model}
    assert usage_roles is not None


async def test_user_can_ask_a_role_that_is_not_attending(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        inbox = Inbox()
        inbox.put(UserMessage.parse("@sentiment_analyst what is the mood?"))
        llm = fake_llm(manager=[Invitation()] * 3)
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    assert "sentiment_analyst" in _speakers(events)
