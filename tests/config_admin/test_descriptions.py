"""Every editable config field explains itself on the settings page."""

import pytest
from pydantic import BaseModel

from core.settings import RiskSettings
from guard.settings import GuardSettings
from meeting.config import MeetingKindConfig, RoleConfig, StageConfig
from scheduler.settings import SchedulerSettings


@pytest.mark.parametrize(
    "model",
    [
        RiskSettings,
        SchedulerSettings,
        GuardSettings,
        MeetingKindConfig,
        StageConfig,
        RoleConfig,
    ],
)
def test_every_editable_field_is_described(model: type[BaseModel]) -> None:
    missing = [n for n, f in model.model_fields.items() if not f.description]
    assert missing == []
