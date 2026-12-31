"""Turning the manager's answer into the roles that attend a stage."""

from meeting.attendance_rules import BENCH_LINE, bench, invite_everyone, resolve
from meeting.config import (
    DEFAULT_CORE,
    AttendanceConfig,
    MeetingKindConfig,
    StageConfig,
    StageKind,
)
from meeting.llm import LlmRequest

ANALYSTS = StageConfig(
    kind=StageKind.ANALYSTS,
    roles=(
        "technical_analyst",
        "fundamentals_analyst",
        "news_analyst",
        "sentiment_analyst",
    ),
)
DEBATE = StageConfig(
    kind=StageKind.DEBATE, roles=("bull_researcher", "bear_researcher")
)
CORE = AttendanceConfig()
DEFAULT_KIND = MeetingKindConfig(
    stages=(ANALYSTS,),
    debate_rounds=1,
    countdown_s=None,
    llm_timeout_s=60,
    meeting_timeout_s=300,
)


def test_bench_is_stage_roles_outside_core() -> None:
    assert bench(ANALYSTS, DEFAULT_CORE) == (
        "fundamentals_analyst",
        "news_analyst",
        "sentiment_analyst",
    )
    assert bench(DEBATE, DEFAULT_CORE) == ("bull_researcher", "bear_researcher")


def test_core_always_attends_and_invalid_names_are_ignored() -> None:
    resolved = resolve(
        ANALYSTS, CORE, ["news_analyst", "ghost", "trader", "technical_analyst"], ()
    )
    assert resolved.attending == ("technical_analyst", "news_analyst")
    assert resolved.invited == ("news_analyst",)
    assert resolved.ignored == ("ghost", "trader", "technical_analyst")
    assert resolved.capped == ()


def test_checkpoint_timeout_is_short() -> None:
    from meeting.attendance import checkpoint_timeout

    lite = DEFAULT_KIND.model_copy(update={"llm_timeout_s": 60})
    assert checkpoint_timeout(lite, AttendanceConfig()) == 15
    assert (
        checkpoint_timeout(
            lite.model_copy(update={"llm_timeout_s": 5}), AttendanceConfig()
        )
        == 5
    )


def test_cap_counts_analyst_invites() -> None:
    capped = AttendanceConfig(max_analyst_invites=1)
    resolved = resolve(ANALYSTS, capped, ["news_analyst", "sentiment_analyst"], ())
    assert resolved.attending == ("technical_analyst", "news_analyst")
    assert resolved.capped == ("sentiment_analyst",)


def test_pins_attend_and_do_not_use_the_cap() -> None:
    capped = AttendanceConfig(max_analyst_invites=1)
    resolved = resolve(ANALYSTS, capped, ["news_analyst"], {"fundamentals_analyst"})
    assert resolved.attending == (
        "technical_analyst",
        "fundamentals_analyst",
        "news_analyst",
    )


def test_debate_is_whole_group_or_nobody() -> None:
    assert resolve(DEBATE, CORE, ["bull_researcher"], ()).attending == (
        "bull_researcher",
        "bear_researcher",
    )
    assert resolve(DEBATE, CORE, [], ()).attending == ()
    assert resolve(DEBATE, CORE, [], {"bear_researcher"}).attending == (
        "bull_researcher",
        "bear_researcher",
    )
    # A cap of 0 limits analysts only.
    no_analysts = AttendanceConfig(max_analyst_invites=0)
    assert len(resolve(DEBATE, no_analysts, ["bear_researcher"], ()).attending) == 2


def test_duplicates_count_once() -> None:
    resolved = resolve(ANALYSTS, CORE, ["news_analyst", "news_analyst"], ())
    assert resolved.attending == ("technical_analyst", "news_analyst")


def test_invite_everyone_reads_the_bench_line() -> None:
    request = LlmRequest(
        role_id="manager",
        model="m",
        system="s",
        messages=["intro", f"{BENCH_LINE}news_analyst, sentiment_analyst", "q"],
    )
    assert invite_everyone(request).invite == ["news_analyst", "sentiment_analyst"]
