"""``@coach``: the message starts a reflection now, with the user's request as
the coach's first task, and never reaches a meeting."""

from meeting.store import MeetingStatus
from reflection.coach import ReflectionBusy
from reflection.directed import coach_directive, request_reflection
from reflection.schemas import Findings, FollowUp, Mistake, Verdict
from tests.reflection.test_coach import (
    MEETINGS,
    NOW,
    ROLES,
    Setup,
    _meeting,
    _run,
    setup,  # noqa: F401  (the fixture)
)

COACH = MEETINGS.reflection.coach


def test_a_message_to_the_coach_by_id_or_display_name_is_a_directive() -> None:
    assert coach_directive("@coach make trader less aggressive", ROLES, COACH) == (
        "make trader less aggressive"
    )
    name = ROLES.get(COACH).display_name
    assert coach_directive(f"@{name} fix trader", ROLES, COACH) == "fix trader"


def test_other_messages_are_not_directives() -> None:
    assert coach_directive("hello", ROLES, COACH) is None
    assert coach_directive("@trader why?", ROLES, COACH) is None
    assert coach_directive("coach, fix trader", ROLES, COACH) is None


def test_the_coach_named_with_nothing_to_do_is_empty() -> None:
    assert coach_directive("@coach", ROLES, COACH) == ""
    assert coach_directive("@coach   ", ROLES, COACH) == ""


def test_a_long_request_is_cut() -> None:
    assert len(coach_directive("@coach " + "x" * 900, ROLES, COACH) or "") == 500


async def _no_refusal() -> str | None:
    return None


async def test_an_empty_request_unset_reflector_and_budget_are_refused(
    setup: Setup,  # noqa: F811
) -> None:
    assert (await request_reflection(setup.reflector, "", refusal=_no_refusal)).key == (
        "coach_empty"
    )
    assert (await request_reflection(None, "x", refusal=_no_refusal)).key == (
        "coach_unavailable"
    )

    async def over() -> str | None:
        return "daily budget used"

    refused = await request_reflection(setup.reflector, "x", refusal=over)
    assert (refused.key, refused.reason) == ("coach_over_budget", "daily budget used")
    assert await setup.store.reflections() == []


async def test_a_busy_coach_says_so(setup: Setup) -> None:  # noqa: F811
    await setup.store.start_reflection("manual", NOW)
    outcome = await request_reflection(
        setup.reflector, "fix trader", refusal=_no_refusal
    )
    assert outcome.key == "coach_busy"
    assert issubclass(ReflectionBusy, Exception)


async def test_the_request_starts_a_reflection_and_is_the_first_task(
    setup: Setup,  # noqa: F811
) -> None:
    await _meeting(setup.store, "m-1")
    mistake = Mistake(
        role_id="trader", meeting_id="m-1", what="too bullish", question="Why?"
    )
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s", mistakes=[mistake]),
        FollowUp(),
        Verdict(headline="Trader tamed", summary="s"),
    )
    setup.llm.add_steps("trader", "I overweighted the rumour.")
    outcome = await request_reflection(
        setup.reflector, "make the Trader less aggressive", refusal=_no_refusal
    )
    await setup.reflector.wait()
    assert outcome.key == "coach_started"
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    assert record.trigger.startswith("user: make the Trader less aggressive")
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    joined = " ".join(first.messages)
    assert "The user asked you directly: 'make the Trader less aggressive'" in joined
    assert "It names: trader." in joined
    assert "first task" in joined


async def test_the_named_roles_prompt_is_shown_so_it_can_be_rewritten(
    setup: Setup,  # noqa: F811
) -> None:
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(headline="h", summary="s"),
    )
    await request_reflection(
        setup.reflector, "rewrite the trader prompt", refusal=_no_refusal
    )
    await setup.reflector.wait()
    verdict_call = [c for c in setup.llm.calls if c.role_id == "coach"][-1]
    assert "trader" in " ".join(verdict_call.messages).lower()
    assert "Settle that first" in " ".join(verdict_call.messages)


async def test_it_runs_even_when_no_meeting_finished(setup: Setup) -> None:  # noqa: F811
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(headline="Nothing yet", summary="s"),
    )
    await request_reflection(setup.reflector, "look at trader", refusal=_no_refusal)
    await setup.reflector.wait()
    record = (await setup.store.reflections())[0]
    assert record.status == "done", record.error
    first = next(c for c in setup.llm.calls if c.role_id == "coach")
    assert "No meeting finished in the review period." in first.messages[0]


async def test_the_user_is_told_when_it_finishes(setup: Setup) -> None:  # noqa: F811
    told: list[int] = []

    async def done(reflection_id: int) -> None:
        told.append(reflection_id)

    setup.reflector._on_done = done  # pyright: ignore[reportPrivateUsage]
    await _meeting(setup.store, "m-1")
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(headline="h", summary="s"),
    )
    await request_reflection(setup.reflector, "look at trader", refusal=_no_refusal)
    await setup.reflector.wait()
    assert told == [(await setup.store.reflections())[0].reflection_id]
    # A weekly or manual reflection is not announced.
    setup.llm.add_steps(
        "coach",
        Findings(headline="h", summary="s"),
        Verdict(headline="h", summary="s"),
    )
    await _run(setup)
    assert len(told) == 1
    assert MeetingStatus.FINISHED is not None
