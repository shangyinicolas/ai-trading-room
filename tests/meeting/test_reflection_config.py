from datetime import time
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from core.settings import load_example_settings
from meeting.config import (
    MeetingConfig,
    ReflectionConfig,
    RolesConfig,
    coach_problem,
    deletable_roles,
    validate_meeting_safety,
)
from meeting.context import MeetingContext
from meeting.demo import CONFIG_DIR
from meeting.inbox_handling import resolve_role


def _examples() -> tuple[MeetingConfig, RolesConfig]:
    meeting = load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    return meeting, roles


def test_defaults() -> None:
    meeting, _ = _examples()
    reflection = meeting.reflection
    assert reflection.max_lessons_per_role == 5
    assert reflection.weekday == 4
    assert reflection.at == time(16, 30)
    assert reflection.coach == "coach"
    assert reflection.lesson_max_chars == 200
    assert reflection.prompt_growth_limit == 0.2


def test_bounds_rejected() -> None:
    with pytest.raises(ValidationError):
        ReflectionConfig(max_interviews=6)
    with pytest.raises(ValidationError):
        ReflectionConfig(prompt_growth_limit=1.5)
    with pytest.raises(ValidationError):
        ReflectionConfig(weekday=7)


def test_examples_have_a_valid_coach() -> None:
    meeting, roles = _examples()
    assert coach_problem(meeting, roles) is None


def test_missing_coach_is_a_reason_not_an_error() -> None:
    meeting, roles = _examples()
    without = roles.model_copy(
        update={"roles": tuple(r for r in roles.roles if r.id != "coach")}
    )
    validate_meeting_safety(meeting, without)
    reason = coach_problem(meeting, without)
    assert reason is not None
    assert "coach" in reason
    # The roles page's add flow puts a role into the analyst stages, which a
    # coach may not sit in: point at the example entry instead.
    assert "roles.example.yaml" in reason
    assert "roles page" not in reason


def test_coach_in_a_stage_is_a_problem() -> None:
    meeting, roles = _examples()
    kind = meeting.meetings["premarket"]
    stages = tuple(
        s.model_copy(update={"roles": (*s.roles, "coach")})
        if s.kind.value == "analysts"
        else s
        for s in kind.stages
    )
    changed = meeting.model_copy(
        update={
            "meetings": {
                **meeting.meetings,
                "premarket": kind.model_copy(update={"stages": stages}),
            }
        }
    )
    assert coach_problem(changed, roles) is not None


def test_coach_is_not_deletable() -> None:
    meeting, roles = _examples()
    assert "coach" not in deletable_roles(meeting, roles)
    assert "sentiment_analyst" in deletable_roles(meeting, roles)


def test_coach_cannot_be_mentioned() -> None:
    _, roles = _examples()
    ctx = cast(MeetingContext, SimpleNamespace(roles=roles, reflection_coach="coach"))
    assert resolve_role(ctx, "coach") is None
    assert resolve_role(ctx, "trader") == "trader"
