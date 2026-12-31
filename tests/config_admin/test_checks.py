"""Saves run the startup rules, the cross-file rules, and spot loosening."""

import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from backend.config_admin.checks import (
    RULES,
    ConfigInvalid,
    Loosening,
    loosenings,
    validate_group,
)
from core.settings import RiskSettings
from guard.settings import GuardSettings
from scheduler.settings import SchedulerSettings

CONFIG = Path(__file__).resolve().parents[2] / "config"


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    (config / "local").mkdir(parents=True)
    for example in CONFIG.glob("*.example.yaml"):
        shutil.copy(example, config / example.name)
    for name in ("roles", "meeting"):
        shutil.copy(CONFIG / f"{name}.example.yaml", config / "local" / f"{name}.yaml")
    shutil.copytree(CONFIG.parent / "prompts", tmp_path / "prompts")
    shutil.copytree(CONFIG.parent / "skills", tmp_path / "skills")
    return config


def _values(config_dir: Path, name: str) -> dict[str, Any]:
    text = (config_dir / f"{name}.example.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def _errors(excinfo: pytest.ExceptionInfo[ConfigInvalid]) -> dict[str, str]:
    return {e.field: e.message for e in excinfo.value.errors}


def test_valid_values_return_the_model(config_dir: Path) -> None:
    model = validate_group(
        config_dir.parent, config_dir, "risk", _values(config_dir, "risk")
    )
    assert isinstance(model, RiskSettings)


def test_invalid_value_names_the_field(config_dir: Path) -> None:
    values = _values(config_dir, "risk") | {"max_positions": 0}
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "risk", values)
    assert "max_positions" in _errors(excinfo)


def test_nested_error_uses_a_dotted_path(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    values["meetings"]["premarket"]["debate_rounds"] = 0
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", values)
    assert "meetings.premarket.debate_rounds" in _errors(excinfo)


def test_llm_role_with_broker_trading_is_refused(config_dir: Path) -> None:
    values = _values(config_dir, "roles")
    values["roles"][0]["mcp_servers"].append("broker-trading")
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "roles", values)
    assert "broker-trading" in " ".join(_errors(excinfo).values())


def test_llm_role_with_an_order_tool_is_refused(config_dir: Path) -> None:
    values = _values(config_dir, "roles")
    values["roles"][0]["tools"] = {"market-data": ["place_order"]}
    with pytest.raises(ConfigInvalid):
        validate_group(config_dir.parent, config_dir, "roles", values)


def test_stage_naming_an_unknown_role_is_refused(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    values["meetings"]["premarket"]["stages"][1]["roles"] = ["ghost"]
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", values)
    assert "ghost" in " ".join(_errors(excinfo).values())


def test_llm_role_model_needs_a_price(config_dir: Path) -> None:
    values = _values(config_dir, "roles")
    values["roles"][0]["model"] = "no-such-model"
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "roles", values)
    assert "no-such-model" in " ".join(_errors(excinfo).values())


def test_guard_offset_beyond_the_risk_deviation_is_refused(config_dir: Path) -> None:
    guard = _values(config_dir, "guard") | {"sell_offset_pct": "0.02"}
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "guard", guard)
    assert "sell_offset_pct" in _errors(excinfo)


def test_risk_deviation_below_the_guard_offset_is_refused(config_dir: Path) -> None:
    risk = _values(config_dir, "risk") | {"limit_price_max_deviation_pct": "0.001"}
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "risk", risk)
    assert "limit_price_max_deviation_pct" in _errors(excinfo)


def test_cross_checks_read_the_local_file_first(config_dir: Path) -> None:
    local_guard = _values(config_dir, "guard") | {"sell_offset_pct": "0.0001"}
    (config_dir / "local" / "guard.yaml").write_text(
        yaml.safe_dump(local_guard), encoding="utf-8"
    )
    risk = _values(config_dir, "risk") | {"limit_price_max_deviation_pct": "0.001"}
    assert isinstance(
        validate_group(config_dir.parent, config_dir, "risk", risk), RiskSettings
    )


def _risk(**changes: str) -> RiskSettings:
    base = yaml.safe_load((CONFIG / "risk.example.yaml").read_text(encoding="utf-8"))
    return RiskSettings.model_validate(base | changes)


def test_raising_a_weight_cap_is_loosening() -> None:
    old = _risk(stock_max_weight_pct="0.20")
    new = _risk(stock_max_weight_pct="0.30")
    assert loosenings("risk", old, new) == [
        Loosening(field="stock_max_weight_pct", old="0.20", new="0.30")
    ]


def test_lowering_a_weight_cap_is_not_loosening() -> None:
    old = _risk(stock_max_weight_pct="0.20")
    assert loosenings("risk", old, _risk(stock_max_weight_pct="0.15")) == []


def test_lowering_the_cash_floor_is_loosening() -> None:
    old = _risk(cash_hard_floor_pct="0.10")
    new = _risk(cash_hard_floor_pct="0.05")
    assert [x.field for x in loosenings("risk", old, new)] == ["cash_hard_floor_pct"]


def test_raising_the_daily_budget_is_loosening() -> None:
    base = yaml.safe_load((CONFIG / "scheduler.example.yaml").read_text("utf-8"))
    old = SchedulerSettings.model_validate(base)
    new = old.model_copy(update={"daily_budget_usd": Decimal("3.00")})
    assert [x.field for x in loosenings("scheduler", old, new)] == ["daily_budget_usd"]


def test_raising_the_guard_stop_distance_is_loosening() -> None:
    base = yaml.safe_load((CONFIG / "guard.example.yaml").read_text("utf-8"))
    old = GuardSettings.model_validate(base)
    new = old.model_copy(update={"stop_atr": Decimal(3)})
    assert [x.field for x in loosenings("guard", old, new)] == ["stop_atr"]


def test_invalid_current_file_needs_confirmation() -> None:
    # An unreadable file cannot prove the change is not looser.
    assert [x.field for x in loosenings("risk", None, _risk())] == ["*"]


def _guard(**changes: object) -> GuardSettings:
    base = yaml.safe_load((CONFIG / "guard.example.yaml").read_text("utf-8"))
    return GuardSettings.model_validate(base | changes)


@pytest.mark.parametrize(
    ("field", "value"),
    [("tick_s", 60.0), ("alert_after_s", 3600.0), ("max_attempts", 1)],
)
def test_weakening_the_guard_is_loosening(field: str, value: object) -> None:
    assert [
        x.field for x in loosenings("guard", _guard(), _guard(**{field: value}))
    ] == [field]


def test_every_risk_field_has_exactly_one_direction() -> None:
    assert set(RULES["risk"]) == set(RiskSettings.model_fields)


def test_enabled_scheduler_needs_both_meeting_kinds(config_dir: Path) -> None:
    scheduler = _values(config_dir, "scheduler") | {"enabled": True}
    (config_dir / "local" / "scheduler.yaml").write_text(
        yaml.safe_dump(scheduler), encoding="utf-8"
    )
    (config_dir / "local" / "meeting.yaml").unlink()  # no file: kinds not fixed yet
    meeting = _values(config_dir, "meeting")
    del meeting["meetings"]["lite"]
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", meeting)
    assert "lite" in " ".join(_errors(excinfo).values())


def test_without_a_scheduler_file_a_meeting_kind_may_go(config_dir: Path) -> None:
    (config_dir / "local" / "meeting.yaml").unlink()
    meeting = _values(config_dir, "meeting")
    del meeting["meetings"]["lite"]
    validate_group(config_dir.parent, config_dir, "meeting", meeting)


def _stage(values: dict[str, Any], kind: str) -> dict[str, Any]:
    return next(
        s for s in values["meetings"]["premarket"]["stages"] if s["kind"] == kind
    )


def test_stage_without_roles_is_refused(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    _stage(values, "debate")["roles"] = []
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", values)
    assert "debate" in " ".join(_errors(excinfo).values())


def test_single_speaker_stage_takes_one_role(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    _stage(values, "trader")["roles"] = ["trader", "research_manager"]
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", values)
    assert "trader" in " ".join(_errors(excinfo).values())


def test_execution_role_only_runs_the_execution_stage(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    _stage(values, "analysts")["roles"].append("execution")
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "meeting", values)
    assert "analysts" in " ".join(_errors(excinfo).values())


def test_roles_cannot_be_removed_or_change_kind(config_dir: Path) -> None:
    values = _values(config_dir, "roles")
    values["roles"] = [r for r in values["roles"] if r["id"] != "manager"]
    with pytest.raises(ConfigInvalid):
        validate_group(config_dir.parent, config_dir, "roles", values)
    values = _values(config_dir, "roles")
    values["roles"][0]["kind"] = "code"
    with pytest.raises(ConfigInvalid):
        validate_group(config_dir.parent, config_dir, "roles", values)


def test_meeting_kinds_cannot_be_added_or_removed(config_dir: Path) -> None:
    values = _values(config_dir, "meeting")
    values["meetings"]["extra"] = values["meetings"]["lite"]
    with pytest.raises(ConfigInvalid):
        validate_group(config_dir.parent, config_dir, "meeting", values)


def test_prompt_path_must_stay_in_prompts_and_exist(config_dir: Path) -> None:
    for bad in (".env", "../x.md", "prompts/../.env", "prompts/missing.md"):
        values = _values(config_dir, "roles")
        values["roles"][0]["prompt"] = bad
        with pytest.raises(ConfigInvalid):
            validate_group(config_dir.parent, config_dir, "roles", values)


def test_skill_file_must_exist(config_dir: Path) -> None:
    values = _values(config_dir, "roles")
    values["roles"][0]["skills"] = ["no-such-skill"]
    with pytest.raises(ConfigInvalid) as excinfo:
        validate_group(config_dir.parent, config_dir, "roles", values)
    assert "no-such-skill" in " ".join(_errors(excinfo).values())
