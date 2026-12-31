"""The coach's reflection: material, interviews, verdict, one save."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pytest

from core.clock import FixedClock
from core.settings import load_example_settings
from meeting.config import MeetingConfig, RolesConfig
from meeting.costs import PricingConfig
from meeting.demo import CONFIG_DIR, PROJECT_ROOT
from meeting.fake_llm import FakeLlm
from meeting.store import MeetingStore, NewProposal
from reflection.coach import ReflectionBusy, ReflectionUnavailable, Reflector
from reflection.rules import LessonPlan
from reflection.schemas import (
    Findings,
    FollowUp,
    LessonOp,
    Mistake,
    ProposalIn,
    SymbolLessonOp,
    Verdict,
)
from tests.reflection.test_material import NOW, Broker, _meeting, _say

ROLES = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
MEETINGS = load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
PRICING = load_example_settings(PricingConfig, "pricing", CONFIG_DIR)
NEWS_PROMPT = (PROJECT_ROOT / "prompts" / "news_analyst.md").read_text(encoding="utf-8")
TEMPLATE = (PROJECT_ROOT / "prompts" / "analyst_template.md").read_text(
    encoding="utf-8"
)


@dataclass
class Setup:
    store: MeetingStore
    llm: FakeLlm
    reflector: Reflector


@pytest.fixture
async def setup(tmp_path: Path) -> AsyncIterator[Setup]:
    store = await MeetingStore.open(tmp_path / "meetings.db")
    llm = FakeLlm()
    reflector = Reflector(
        store=store,
        coach_llm=llm,
        role_llm=llm,
        broker=Broker(),
        pricing=PRICING,
        clock=FixedClock(NOW),
        project_root=PROJECT_ROOT,
        roles=ROLES,
        meetings=MEETINGS,
    )
    yield Setup(store, llm, reflector)
    await reflector.close()
    await store.close()


async def _run(s: Setup) -> int:
    reflection_id = await s.reflector.start("manual")
    await s.reflector.wait()
    return reflection_id


async def test_no_meetings_no_llm_call(setup: Setup) -> None:
    reflection_id = await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "no_material"
    assert setup.llm.calls == []
    assert await setup.store.llm_usage_count(f"reflection:{reflection_id}") == 0


async def test_full_flow_with_interview(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    mistake = Mistake(
        role_id="news_analyst",
        meeting_id="m-1",
        what="took a rumour as fact",
        question="Why did you trust it?",
    )
    rewrite = NEWS_PROMPT.replace("\n\n", "\n\nFlag single-source rumours.\n\n", 1)
    setup.llm.add_steps(
        "coach",
        Findings(headline="Rumours", summary="One mistake.", mistakes=[mistake]),
        FollowUp(question="What will you do next time?"),
        Verdict(
            headline="Rumours cost us",
            summary="Single sources.",
            lessons=[
                LessonOp(
                    action="add",
                    role_id="news_analyst",
                    text="Treat a single-source rumour as unconfirmed.",
                    basis="process",
                )
            ],
            proposals=[
                ProposalIn(
                    kind="prompt",
                    role_id="news_analyst",
                    reason="three rumour mistakes",
                    prompt_text=rewrite,
                )
            ],
        ),
    )
    setup.llm.add_steps(
        "news_analyst",
        "I read one report and rated it bullish.",
        "Only one source, I did not flag it.",
        "Mark it unconfirmed.",
    )
    reflection_id = await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    assert record.headline == "Rumours cost us"
    interview = record.interviews[0]
    assert interview["role_id"] == "news_analyst"
    assert [t["speaker"] for t in interview["turns"]] == [
        "coach",
        "news_analyst",
        "coach",
        "news_analyst",
        "coach",
        "news_analyst",
    ]
    assert "why did you decide as you did" in interview["turns"][0]["text"]
    assert interview["turns"][2]["text"] == "Why did you trust it?"
    lessons = await setup.store.active_lessons()
    assert [lesson.text for lesson in lessons] == [
        "Treat a single-source rumour as unconfirmed."
    ]
    assert [(p.kind, p.status) for p in record.proposals] == [("prompt", "pending")]
    assert await setup.store.llm_usage_count(f"reflection:{reflection_id}") == 6
    requests = [c for c in setup.llm.calls if c.role_id == "news_analyst"]
    assert "Why did you trust it?" not in "\n".join(requests[0].messages)
    assert "Why did you trust it?" in requests[1].messages[-1]
    assert "I read one report" in requests[1].messages[-1]


async def test_interview_error_continues(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(
            headline="h",
            summary="s",
            mistakes=[
                Mistake(
                    role_id="news_analyst", meeting_id="m-1", what="w", question="q"
                )
            ],
        ),
        Verdict(headline="h2", summary="s2"),
    )
    setup.llm.add_steps("news_analyst", RuntimeError("model down"))
    await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "done"
    assert "model down" in record.interviews[0]["error"]


async def test_verdict_failure_saves_nothing(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach", Findings(headline="h", summary="s"), RuntimeError("verdict broke")
    )
    await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "failed"
    assert "verdict broke" in (record.error or "")
    assert await setup.store.active_lessons() == []
    assert record.proposals == []


async def test_invalid_proposal_is_stored_failed(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            proposals=[ProposalIn(kind="remove_role", role_id="trader", reason="r")],
        ),
    )
    await _run(setup)
    proposal = (await setup.store.reflections())[0].proposals[0]
    assert proposal.status == "failed"
    assert proposal.result


async def test_busy_and_unavailable(setup: Setup) -> None:
    await setup.store.start_reflection("manual", NOW)
    with pytest.raises(ReflectionBusy):
        await setup.reflector.start("manual")
    without = ROLES.model_copy(
        update={"roles": tuple(r for r in ROLES.roles if r.id != "coach")}
    )
    setup.reflector.update_config(roles=without, meetings=MEETINGS)
    assert setup.reflector.problem() is not None
    with pytest.raises(ReflectionUnavailable):
        await setup.reflector.start("manual")


async def test_lessons_capped_end_to_end(setup: Setup) -> None:
    first = await setup.store.start_reflection("manual", NOW)
    assert first is not None
    await setup.store.finish_reflection(
        first,
        status="done",
        at=NOW,
        plan=LessonPlan(add=[("trader", f"lesson {i}") for i in range(5)]),
    )
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            lessons=[
                LessonOp(action="add", role_id="trader", text="sixth", basis="process")
            ],
        ),
    )
    await _run(setup)
    assert len(await setup.store.active_lessons()) == 5
    record = (await setup.store.reflections())[0]
    assert any("limit" in note for note in record.notes)


async def test_an_outcome_lesson_without_a_sample_is_dropped(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            lessons=[
                LessonOp(action="add", role_id="news_analyst", text="from one loss")
            ],
        ),
    )
    await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    assert await setup.store.active_lessons() == []
    assert any("needs 20 scored calls, it has 0" in note for note in record.notes)
    verdict_call = [c for c in setup.llm.calls if c.role_id == "coach"][-1]
    assert "basis" in verdict_call.messages[-1]
    assert "fewer than 20 scored 1-day calls" in verdict_call.messages[-1]


async def _file_lesson(
    setup: Setup, role_id: str, text: str, replaces: int | None = None
) -> int:
    reflection_id = await setup.store.start_reflection("manual", NOW)
    assert reflection_id is not None
    await setup.store.finish_reflection(
        reflection_id,
        status="done",
        at=NOW,
        proposals=[
            NewProposal(
                kind="lesson",
                role_id=role_id,
                payload={"text": text, "replaces": replaces},
                reason="r",
                base_fingerprint="x",
            )
        ],
    )
    return (await setup.store.reflections())[0].proposals[0].proposal_id


async def test_lessons_for_deciding_roles_wait_for_approval(setup: Setup) -> None:
    first = await setup.store.start_reflection("manual", NOW)
    assert first is not None
    await setup.store.finish_reflection(
        first, status="done", at=NOW, plan=LessonPlan(add=[("trader", "old trader")])
    )
    old = (await setup.store.active_lessons())[0]
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            lessons=[
                LessonOp(
                    action="add",
                    role_id="portfolio_manager",
                    text="Hold until the stop breaks.",
                    basis="process",
                ),
                LessonOp(
                    action="replace",
                    role_id="trader",
                    lesson_id=old.lesson_id,
                    text="new trader",
                    basis="process",
                ),
                LessonOp(
                    action="add",
                    role_id="news_analyst",
                    text="Date each catalyst.",
                    basis="process",
                ),
            ],
        ),
    )
    await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    active = [(x.role_id, x.text) for x in await setup.store.active_lessons()]
    assert active == [("trader", "old trader"), ("news_analyst", "Date each catalyst.")]
    held = [(p.kind, p.role_id, p.status, p.payload) for p in record.proposals]
    assert held == [
        (
            "lesson",
            "portfolio_manager",
            "pending",
            {"text": "Hold until the stop breaks.", "replaces": None},
        ),
        (
            "lesson",
            "trader",
            "pending",
            {
                "text": "new trader",
                "replaces": old.lesson_id,
                "replaced_text": "old trader",
            },
        ),
    ]
    assert "approval" in record.proposals[0].reason


async def test_a_lesson_waiting_to_be_replaced_does_not_expire(setup: Setup) -> None:
    first = await setup.store.start_reflection("manual", NOW - timedelta(days=40))
    assert first is not None
    await setup.store.finish_reflection(
        first,
        status="done",
        at=NOW - timedelta(days=40),
        plan=LessonPlan(add=[("trader", "old trader")]),
    )
    old = (await setup.store.active_lessons())[0]
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            lessons=[
                LessonOp(
                    action="replace",
                    role_id="trader",
                    lesson_id=old.lesson_id,
                    text="new trader",
                    basis="process",
                )
            ],
        ),
    )
    await _run(setup)
    assert [x.text for x in await setup.store.active_lessons()] == ["old trader"]
    proposal = (await setup.store.reflections())[0].proposals[0]
    assert await setup.store.accept_lesson_proposal(
        proposal.proposal_id, max_per_role=5, at=NOW
    ) == ("accepted", None)


async def test_an_accepted_lesson_replaces_or_is_refused(setup: Setup) -> None:
    store = setup.store
    first = await store.start_reflection("manual", NOW)
    assert first is not None
    await store.finish_reflection(
        first, status="done", at=NOW, plan=LessonPlan(add=[("trader", "old")])
    )
    old = (await store.active_lessons())[0]
    first_id = await _file_lesson(setup, "trader", "first try", old.lesson_id)
    replace_id = await _file_lesson(setup, "trader", "new", old.lesson_id)
    statuses = [p.status for r in await store.reflections() for p in r.proposals]
    assert statuses == ["pending", "stale"]
    with pytest.raises(LookupError):
        await store.accept_lesson_proposal(first_id, max_per_role=5, at=NOW)
    assert await store.accept_lesson_proposal(replace_id, max_per_role=5, at=NOW) == (
        "accepted",
        None,
    )
    assert [x.text for x in await store.active_lessons()] == ["new"]
    again_id = await _file_lesson(setup, "trader", "newer", old.lesson_id)
    status, _ = await store.accept_lesson_proposal(again_id, max_per_role=5, at=NOW)
    assert status == "stale"
    assert [x.text for x in await store.active_lessons()] == ["new"]
    full_id = await _file_lesson(setup, "trader", "one too many")
    status, result = await store.accept_lesson_proposal(full_id, max_per_role=1, at=NOW)
    assert status == "failed"
    assert "delete one first" in (result or "")
    assert [x.text for x in await store.active_lessons()] == ["new"]
    with pytest.raises(LookupError):
        await store.accept_lesson_proposal(full_id, max_per_role=5, at=NOW)


async def test_close_cancels_running(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps("coach", Findings(headline="h", summary="s"))
    slow = FakeLlm(delay_s=5)
    setup.reflector._coach_llm = slow  # pyright: ignore[reportPrivateUsage]
    await setup.reflector.start("manual")
    await asyncio.sleep(0)
    await setup.reflector.close()


async def test_verdict_sees_interviewed_prompts_and_template(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    mistake = Mistake(role_id="news_analyst", meeting_id="m-1", what="w", question="q")
    setup.llm.add_steps(
        "coach", Findings(headline="h", summary="s", mistakes=[mistake])
    )
    await _run(setup)
    verdict_call = [c for c in setup.llm.calls if c.role_id == "coach"][-1]
    joined = "\n".join(verdict_call.messages)
    assert NEWS_PROMPT in joined
    assert TEMPLATE in joined
    assert f"{len(NEWS_PROMPT)} characters" in joined


async def test_prompt_rewrite_of_unseen_role_fails(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            proposals=[
                ProposalIn(
                    kind="prompt",
                    role_id="news_analyst",
                    reason="r",
                    prompt_text=NEWS_PROMPT,
                )
            ],
        ),
    )
    await _run(setup)
    proposal = (await setup.store.reflections())[0].proposals[0]
    assert proposal.status == "failed"
    assert "did not see" in (proposal.result or "")


async def test_material_lists_prompt_lengths(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    await _run(setup)
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    assert f"prompt {len(NEWS_PROMPT)} characters" in first.messages[0]


async def test_the_coach_is_pointed_at_the_roles_the_user_pushed_back_on(
    setup: Setup,
) -> None:
    await _meeting(setup.store, "m-1")
    await _say(
        setup.store, "m-1", "why so bullish?", mention="trader", answer_from="trader"
    )
    mistake = Mistake(
        role_id="trader", meeting_id="m-1", what="too bullish", question="Why?"
    )
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s", mistakes=[mistake]),
        FollowUp(),
        Verdict(headline="h", summary="s"),
    )
    setup.llm.add_steps("trader", "I overweighted the rumour.")
    await _run(setup)
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    assert "## User feedback" in first.messages[0]
    assert "pushed back on these roles" in first.messages[1]
    assert "trader" in first.messages[1]
    interview = next(c for c in setup.llm.calls if c.role_id == "trader")
    assert "What the user said to you in this meeting" in interview.messages[0]
    assert "why so bullish?" in interview.messages[0]


async def test_with_feedback_turned_off_the_coach_reads_none(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    await _say(setup.store, "m-1", "why so bullish?", mention="trader")
    off = MEETINGS.model_copy(
        update={
            "reflection": MEETINGS.reflection.model_copy(
                update={"use_user_feedback": False}
            )
        }
    )
    setup.reflector.update_config(roles=ROLES, meetings=off)
    await _run(setup)
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    assert "User feedback" not in first.messages[0]
    assert "pushed back" not in first.messages[1]


def test_the_coach_prompt_treats_user_messages_as_leads_not_verdicts() -> None:
    text = (PROJECT_ROOT / "prompts" / "coach.md").read_text(encoding="utf-8")
    assert "a lead, not a verdict" in text
    assert "Do not turn one remark into a blanket rule" in text


async def test_findings_instruction_guides_use_of_the_track_record(
    setup: Setup,
) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps("coach", Findings(headline="h", summary="s"))
    await _run(setup)
    findings_call = next(c for c in setup.llm.calls if c.role_id == "coach")
    instruction = findings_call.messages[-1]
    assert "calls that turned out wrong" in instruction
    assert "one from this period's material" in instruction
    assert "Small samples are not conclusions" in instruction
    assert "not the role's own confidence" in instruction
    assert "never suggest the answer" in instruction
    assert "never the decisions' target weights" in instruction


async def test_the_interview_invites_disagreement_and_no_promise(
    setup: Setup,
) -> None:
    await _meeting(setup.store, "m-1")
    mistake = Mistake(role_id="news_analyst", meeting_id="m-1", what="w", question="q")
    setup.llm.add_steps(
        "coach", Findings(headline="h", summary="s", mistakes=[mistake])
    )
    await _run(setup)
    request = next(c for c in setup.llm.calls if c.role_id == "news_analyst")
    joined = "\n".join(request.messages)
    assert "You may disagree with the coach" in joined
    assert "defend it" in joined
    assert "would do differently" not in joined
    assert "After the fact" in joined


async def test_the_coach_reads_which_tools_each_role_has(setup: Setup) -> None:
    await _meeting(setup.store, "m-1")
    await _run(setup)
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    news = ROLES.get("news_analyst")
    line = next(x for x in first.messages[0].splitlines() if "  news_analyst (" in x)
    assert line.endswith(f"tools: {', '.join(news.mcp_servers)}")
    assert "never blame a role for data it could not get" in first.messages[0]


def test_the_coach_prompt_explains_signals_targets_and_tools() -> None:
    text = (PROJECT_ROOT / "prompts" / "coach.md").read_text(encoding="utf-8")
    assert "target weight is a target, not a trade" in text
    assert "It is not the role's own confidence" in text
    assert "Do not blame a role for data it could not" in text
    assert "under questioning is not evidence of a mistake" in text


async def test_symbol_lessons_end_to_end(setup: Setup) -> None:
    first = await setup.store.start_reflection("manual", NOW)
    assert first is not None
    await setup.store.finish_reflection(
        first,
        status="done",
        at=NOW,
        plan=LessonPlan(symbol_add=[("NVDA", f"old {i}") for i in range(3)]),
    )
    old = await setup.store.active_symbol_lesson_rows()
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(
            headline="h",
            summary="s",
            lessons=[
                LessonOp(
                    action="add",
                    role_id="news_analyst",
                    text="role one",
                    basis="process",
                )
            ],
            symbol_lessons=[
                SymbolLessonOp(action="add", symbol="NVDA", text="over the cap"),
                SymbolLessonOp(
                    action="replace",
                    symbol="NVDA",
                    lesson_id=old[0].lesson_id,
                    text="fresh",
                ),
                SymbolLessonOp(action="add", symbol="AMD", text="amd lesson"),
            ],
        ),
    )
    await _run(setup)
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    assert [lesson.text for lesson in await setup.store.active_lessons()] == [
        "role one"
    ]
    symbol_lessons = await setup.store.active_symbol_lessons()
    assert symbol_lessons["AMD"] == ("amd lesson",)
    assert symbol_lessons["NVDA"] == ("old 1", "old 2", "fresh")
    assert any("limit of 3" in note for note in record.notes)
    verdict_call = setup.llm.calls[-1]
    assert "Symbol lessons" in verdict_call.messages[-1]
    assert "## Current lessons on stocks" in verdict_call.messages[0]


async def test_stale_symbol_lessons_expire(setup: Setup) -> None:
    first = await setup.store.start_reflection("manual", NOW - timedelta(days=40))
    assert first is not None
    await setup.store.finish_reflection(
        first,
        status="done",
        at=NOW - timedelta(days=40),
        plan=LessonPlan(symbol_add=[("NVDA", "stale")]),
    )
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach", Findings(headline="h", summary="s"), Verdict(headline="h", summary="s")
    )
    await _run(setup)
    assert await setup.store.active_symbol_lessons() == {}
    record = (await setup.store.reflections())[0]
    assert [c["action"] for c in record.lesson_changes] == ["expire"]
