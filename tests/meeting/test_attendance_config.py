"""The attendance block in meeting.yaml and the role descriptions."""

from pathlib import Path

import pytest

from core.settings import load_example_settings
from meeting.config import (
    DEFAULT_CORE,
    AttendanceConfig,
    MeetingConfig,
    RoleConfig,
    RoleKind,
    RolesConfig,
    StageConfig,
    StageKind,
    UnsafeMeetingConfigError,
    deletable_roles,
    validate_meeting_safety,
)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
def roles() -> RolesConfig:
    return load_example_settings(RolesConfig, "roles", CONFIG_DIR)


@pytest.fixture
def meetings() -> MeetingConfig:
    return load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)


def _core(meetings: MeetingConfig, *core: str) -> MeetingConfig:
    return meetings.model_copy(update={"attendance": AttendanceConfig(core=core)})


def test_attendance_defaults_when_missing(meetings: MeetingConfig) -> None:
    raw = meetings.model_dump(mode="json")
    raw.pop("attendance", None)
    loaded = MeetingConfig.model_validate(raw)
    assert loaded.attendance.core == DEFAULT_CORE
    assert loaded.attendance.max_analyst_invites == 3
    assert loaded.attendance.dispatch_model is None
    role = RoleConfig(id="x", display_name="X", kind=RoleKind.CODE)
    assert role.description == ""


def test_example_core_is_the_default(meetings: MeetingConfig) -> None:
    assert meetings.attendance.core == DEFAULT_CORE
    assert set(DEFAULT_CORE) == {
        "manager",
        "research_manager",
        "trader",
        "portfolio_manager",
        "technical_analyst",
    }


def test_example_llm_roles_have_descriptions(roles: RolesConfig) -> None:
    assert all(r.description for r in roles.roles if r.kind is RoleKind.LLM)


def test_core_must_hold_single_speaker_roles(
    meetings: MeetingConfig, roles: RolesConfig
) -> None:
    core = tuple(r for r in DEFAULT_CORE if r != "trader")
    with pytest.raises(UnsafeMeetingConfigError, match="trader"):
        validate_meeting_safety(_core(meetings, *core), roles)


@pytest.mark.parametrize("extra", ["execution", "ghost"])
def test_core_roles_must_exist_and_be_llm(
    meetings: MeetingConfig, roles: RolesConfig, extra: str
) -> None:
    with pytest.raises(UnsafeMeetingConfigError, match=extra):
        validate_meeting_safety(_core(meetings, *DEFAULT_CORE, extra), roles)


def test_analysts_stage_needs_a_core_role(
    meetings: MeetingConfig, roles: RolesConfig
) -> None:
    stages = [
        StageConfig(kind=StageKind.ANALYSTS, roles=("news_analyst",))
        if s.kind is StageKind.ANALYSTS
        else s
        for s in meetings.meetings["lite"].stages
    ]
    lite = meetings.meetings["lite"].model_copy(update={"stages": tuple(stages)})
    changed = meetings.model_copy(
        update={"meetings": {**meetings.meetings, "lite": lite}}
    )
    with pytest.raises(UnsafeMeetingConfigError, match="analysts"):
        validate_meeting_safety(changed, roles)


def test_debate_stages_may_have_no_core(
    meetings: MeetingConfig, roles: RolesConfig
) -> None:
    validate_meeting_safety(meetings, roles)


def test_deletable_roles(meetings: MeetingConfig, roles: RolesConfig) -> None:
    assert deletable_roles(meetings, roles) == {
        "fundamentals_analyst",
        "news_analyst",
        "sentiment_analyst",
    }
