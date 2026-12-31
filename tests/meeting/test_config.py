from pathlib import Path

import pytest

from core.settings import load_example_settings
from meeting.config import (
    MeetingConfig,
    MeetingKindConfig,
    RoleKind,
    RolesConfig,
    StageConfig,
    StageKind,
    UnsafeMeetingConfigError,
    validate_meeting_safety,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"


@pytest.fixture
def roles() -> RolesConfig:
    return load_example_settings(RolesConfig, "roles", CONFIG_DIR)


@pytest.fixture
def meetings() -> MeetingConfig:
    return load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)


def _with_stages(
    meetings: MeetingConfig, kind: str, stages: list[StageConfig], **changes: object
) -> MeetingConfig:
    updated = meetings.meetings[kind].model_copy(
        update={"stages": tuple(stages), **changes}
    )
    return meetings.model_copy(
        update={"meetings": {**meetings.meetings, kind: updated}}
    )


def _stages(meetings: MeetingConfig, kind: str) -> list[StageConfig]:
    return list(meetings.meetings[kind].stages)


def test_example_configs_are_safe(roles: RolesConfig, meetings: MeetingConfig) -> None:
    validate_meeting_safety(meetings, roles)
    assert set(meetings.meetings) == {"premarket", "lite", "news"}
    assert len(roles.roles) == 15  # 14 meeting roles and the coach


def test_lite_skips_sentiment_and_risk_debaters(meetings: MeetingConfig) -> None:
    lite = meetings.meetings["lite"]
    used = {role for stage in lite.stages for role in stage.roles}
    assert "sentiment_analyst" not in used
    assert StageKind.RISK_DEBATE not in {stage.kind for stage in lite.stages}
    assert lite.countdown_s == 30
    assert lite.debate_rounds == 1


def test_premarket_has_no_countdown(meetings: MeetingConfig) -> None:
    premarket = meetings.meetings["premarket"]
    assert premarket.countdown_s is None
    assert StageKind.COUNTDOWN not in {s.kind for s in premarket.stages}


def test_rejects_execution_before_portfolio_manager(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = [
        s
        for s in _stages(meetings, "lite")
        if s.kind is not StageKind.PORTFOLIO_MANAGER
    ]
    with pytest.raises(UnsafeMeetingConfigError, match="portfolio"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_rejects_execution_without_manager_report(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = [
        s for s in _stages(meetings, "lite") if s.kind is not StageKind.MANAGER_REPORT
    ]
    with pytest.raises(UnsafeMeetingConfigError, match="report"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_rejects_trading_mcp_on_llm_role(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    trader = roles.get("trader")
    risky = trader.model_copy(update={"mcp_servers": ("broker-trading",)})
    patched = roles.model_copy(
        update={"roles": tuple(risky if r.id == "trader" else r for r in roles.roles)}
    )
    with pytest.raises(UnsafeMeetingConfigError, match="broker-trading"):
        validate_meeting_safety(meetings, patched)


def test_rejects_execution_role_that_is_an_llm(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    execution = roles.get("execution").model_copy(
        update={
            "kind": RoleKind.LLM,
            "model": "claude-haiku-5-5",
            "prompt": "prompts/trader.md",
        }
    )
    patched = roles.model_copy(
        update={
            "roles": tuple(execution if r.id == "execution" else r for r in roles.roles)
        }
    )
    with pytest.raises(UnsafeMeetingConfigError, match="execution"):
        validate_meeting_safety(meetings, patched)


def test_rejects_disabled_inbox_checkpoints(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    unsafe = _with_stages(
        meetings, "lite", _stages(meetings, "lite"), inbox_checkpoints=False
    )
    with pytest.raises(UnsafeMeetingConfigError, match="inbox"):
        validate_meeting_safety(unsafe, roles)


def test_rejects_zero_countdown(roles: RolesConfig, meetings: MeetingConfig) -> None:
    unsafe = _with_stages(meetings, "lite", _stages(meetings, "lite"), countdown_s=0)
    with pytest.raises(UnsafeMeetingConfigError, match="countdown"):
        validate_meeting_safety(unsafe, roles)


def test_rejects_countdown_stage_without_seconds(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    unsafe = _with_stages(meetings, "lite", _stages(meetings, "lite"), countdown_s=None)
    with pytest.raises(UnsafeMeetingConfigError, match="countdown"):
        validate_meeting_safety(unsafe, roles)


def test_rejects_unknown_role_in_stage(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = _stages(meetings, "lite")
    stages[1] = stages[1].model_copy(update={"roles": ("ghost_analyst",)})
    with pytest.raises(UnsafeMeetingConfigError, match="ghost_analyst"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_rejects_manager_close_not_last(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = _stages(meetings, "lite")
    stages.insert(1, stages.pop())
    with pytest.raises(UnsafeMeetingConfigError, match="close"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_every_llm_role_prompt_file_exists(roles: RolesConfig) -> None:
    for role in roles.roles:
        if role.kind is RoleKind.LLM:
            assert role.prompt is not None
            assert (REPO_ROOT / role.prompt).is_file(), role.prompt
        for skill in role.skills:
            assert (REPO_ROOT / "skills" / f"{skill}.md").is_file(), skill


def test_roles_get_unknown_raises(roles: RolesConfig) -> None:
    with pytest.raises(KeyError):
        roles.get("nobody")


def test_llm_role_requires_model() -> None:
    with pytest.raises(ValueError, match="model"):
        RolesConfig.model_validate(
            {
                "roles": [
                    {"id": "x", "display_name": "X", "kind": "llm", "prompt": "p.md"}
                ]
            }
        )


def test_kind_config_defaults_inbox_on() -> None:
    kind = MeetingKindConfig.model_validate(
        {
            "stages": [],
            "debate_rounds": 1,
            "countdown_s": None,
            "llm_timeout_s": 60,
            "meeting_timeout_s": 300,
        }
    )
    assert kind.inbox_checkpoints is True


# --- a market-hours meeting keeps its veto window --------------------------


def test_lite_without_countdown_refused(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = [s for s in _stages(meetings, "lite") if s.kind is not StageKind.COUNTDOWN]
    with pytest.raises(UnsafeMeetingConfigError, match="countdown stage before"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_countdown_after_execution_refused(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    stages = _stages(meetings, "lite")
    countdown = next(s for s in stages if s.kind is StageKind.COUNTDOWN)
    stages.remove(countdown)
    stages.insert(stages.index(stages[-1]), countdown)  # before manager_close
    execution = next(i for i, s in enumerate(stages) if s.kind is StageKind.EXECUTION)
    assert stages.index(countdown) > execution
    with pytest.raises(UnsafeMeetingConfigError, match="countdown stage before"):
        validate_meeting_safety(_with_stages(meetings, "lite", stages), roles)


def test_premarket_without_countdown_allowed(
    roles: RolesConfig, meetings: MeetingConfig
) -> None:
    validate_meeting_safety(meetings, roles)  # premarket has no countdown stage
