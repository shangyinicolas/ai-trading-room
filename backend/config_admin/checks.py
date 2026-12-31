"""Checks a save must pass: the model, the startup rules, rules across files,
and which changes loosen a limit."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from backend.config_admin.registry import GROUPS
from backend.config_admin.yaml_io import MISSING, get_path, read_values
from backend.settings import BackendSettings
from core.settings import BrokerSettings, RiskSettings
from guard.settings import GuardSettings
from meeting.config import (
    MeetingConfig,
    RoleKind,
    RolesConfig,
    UnsafeMeetingConfigError,
    validate_meeting_safety,
)
from meeting.costs import PricingConfig
from newswatch.settings import NewsWatchSettings
from scheduler.settings import SchedulerSettings

SCHEDULED_KINDS = frozenset({"premarket", "lite"})


class FieldError(BaseModel):
    field: str
    """Dotted path of the value, or empty for a rule about the whole file."""
    message: str


class ConfigInvalid(Exception):
    def __init__(self, errors: list[FieldError]) -> None:
        super().__init__("; ".join(f"{e.field}: {e.message}" for e in errors))
        self.errors = errors


class Loosening(BaseModel):
    field: str
    old: str
    new: str


type Rule = Callable[[Any, Any], bool]
"""(old, new) -> True when the change loosens a limit or raises cost or exposure."""


def _higher(old: Any, new: Any) -> bool:
    return new > old


def _lower(old: Any, new: Any) -> bool:
    return new < old


def _turned_on(old: Any, new: Any) -> bool:
    return old is False and new is True


def _turned_off(old: Any, new: Any) -> bool:
    return old is True and new is False


def _grows(old: Any, new: Any) -> bool:
    return bool(set(new) - set(old))


def _changed(old: Any, new: Any) -> bool:
    return old != new


def _goes_real(old: Any, new: Any) -> bool:
    return old == "fake" and new != "fake"


def _each(rule: Rule, *fields: str) -> dict[str, Rule]:
    return dict.fromkeys(fields, rule)


_SOURCE_ON: dict[str, Rule] = {
    f"sources.{name}.enabled": _turned_on
    for name in (
        "alpaca",
        "fed",
        "white_house",
        "federal_register",
        "ustr",
        "sec_edgar",
        "bls",
    )
}

RULES: dict[str, dict[str, Rule]] = {
    "risk": _each(
        _higher,
        "daily_loss_halt_pct",
        "max_drawdown_halt_pct",
        "stock_max_weight_pct",
        "etf_max_weight_pct",
        "stocks_total_max_pct",
        "inverse_etf_max_weight_pct",
        "inverse_etf_total_max_pct",
        "max_positions",
        "max_opening_orders_per_day",
        "limit_price_max_deviation_pct",
        "quote_max_age_s",
        "stop_loss_atr_multiple",
        "take_profit_atr_multiple",
        "inverse_etf_max_holding_trading_days",
    )
    | _each(
        _lower,
        "cash_hard_floor_pct",
        "cash_reserve_pct",
        "earnings_blackout_trading_days",
        "stop_out_cooldown_trading_days",
        "rebalance_min_delta_pct",
    ),
    # A slower guard or a later alert also weakens protection.
    "guard": _each(
        _higher,
        "stop_atr",
        "take_atr",
        "inverse_max_days",
        "tick_s",
        "alert_after_s",
        "account_alert_drawdown_pct",
    )
    | {"max_attempts": _lower},
    "scheduler": _each(
        _higher, "daily_budget_usd", "monthly_budget_usd", "reprice_max_gap_pct"
    )
    | {
        "enabled": _turned_on,
        "move_threshold_pct": _lower,
        "quiet_check.enabled": _turned_off,
        "quiet_check.full_meeting_every_days": _lower,
    },
    "newswatch": {
        "triage.daily_budget_usd": _higher,
        "waker.threshold": _lower,
        "waker.briefing_threshold": _lower,
        "waker.max_per_day": _higher,
        "waker.cooldown_minutes": _lower,
        "waker.max_symbols": _higher,
        "waker.window_start": _lower,
        "waker.window_end": _higher,
        "waker.trading_days_only": _turned_off,
        "waker.urgencies": _grows,
        "triage.fail_safe_score": _higher,
        "triage.default_rule_score": _higher,
        "filter.max_per_hour": _higher,
        "filter.keywords": _grows,
        "filter.benchmarks": _grows,
        "filter.mega_caps": _grows,
        "earnings.enabled": _turned_on,
        "sources.federal_register.include_trade_notices": _turned_on,
    }
    | _SOURCE_ON,
    # Failure recovery: more or longer retries cost more time and tokens.
    "meeting": {
        "recovery.enabled": _turned_off,
        "recovery.fallback_models": _grows,
        "recovery.retry_budget_s": _higher,
        **{
            f"recovery.rules.{reason}.{knob}": _higher
            for reason in (
                "timeout",
                "rate_limit",
                "overloaded",
                "connection",
                "bad_answer",
            )
            for knob in ("retries", "wait_s")
        },
    },
    # Listening to your phone: turning it on, or taking more per hour, opens
    # the room to more messages.
    "notify": {
        "telegram.inbound.enabled": _turned_on,
        "telegram.inbound.max_per_hour": _higher,
    },
    "pricing": {
        "usd_to_aud": _lower,
        "models.*.input_per_mtok_usd": _lower,
        "models.*.output_per_mtok_usd": _lower,
        "models.*.cache_read_per_mtok_usd": _lower,
        "models.*.cache_write_per_mtok_usd": _lower,
    },
    "universe": {
        "stocks": _grows,
        "etfs": _grows,
        "inverse_etfs": _grows,
        "seed.always": _grows,
        "seed.top_sectors": _higher,
        "seed.stocks_per_sector": _higher,
        "seed.max_stocks": _higher,
        "core.enabled": _turned_on,
        "core.symbol": _changed,
        "core.weak_weight_pct": _higher,
        "core.middle_weight_pct": _higher,
        "core.strong_weight_pct": _higher,
    },
    "backend": {
        "allowed_hosts": _grows,
        "allow_manual_meetings": _turned_on,
        "llm": _goes_real,
        "port": _changed,
    },
    "broker": {"allow_fractional_shares": _turned_on},
    "data": {"moomoo_enabled": _turned_on, "yfinance_enabled": _turned_on},
}
"""Per group, the dotted fields that need the confirm dialog when they move in
the looser direction. ``*``
matches one name. Tightening never needs confirmation."""

INVALID_FILE = Loosening(
    field="*", old="current file is invalid", new="every change needs confirmation"
)


def _path(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location)


def _model(name: str, values: dict[str, Any]) -> BaseModel:
    try:
        return GROUPS[name].model.model_validate(values)
    except ValidationError as error:
        raise ConfigInvalid(
            [
                FieldError(field=_path(e["loc"]), message=e["msg"])
                for e in error.errors()
            ]
        ) from error


def _current(config_dir: Path, name: str) -> BaseModel:
    values, _ = read_values(config_dir, name)
    try:
        return _model(name, values)
    except ConfigInvalid as error:
        raise ConfigInvalid(
            [
                FieldError(
                    field="", message=f"the current {name} file is invalid: {error}"
                )
            ]
        ) from error


def _other[T: BaseModel](
    config_dir: Path, name: str, saving: str, model: BaseModel, kind: type[T]
) -> T:
    found = model if name == saving else _current(config_dir, name)
    assert isinstance(found, kind)
    return found


def _check_meeting(config_dir: Path, name: str, model: BaseModel) -> None:
    meetings = _other(config_dir, "meeting", name, model, MeetingConfig)
    roles = _other(config_dir, "roles", name, model, RolesConfig)
    pricing = _other(config_dir, "pricing", name, model, PricingConfig)
    _check_pair(meetings, roles, pricing)


def _check_pair(
    meetings: MeetingConfig, roles: RolesConfig, pricing: PricingConfig
) -> None:
    try:
        validate_meeting_safety(meetings, roles)
    except UnsafeMeetingConfigError as error:
        raise ConfigInvalid([FieldError(field="", message=str(error))]) from error
    dispatch = meetings.attendance.dispatch_model
    if dispatch is not None and dispatch not in pricing.models:
        raise ConfigInvalid(
            [
                FieldError(
                    field="attendance.dispatch_model",
                    message=f"{dispatch} has no price in pricing.yaml, so its cost "
                    "cannot be counted",
                )
            ]
        )
    unpriced = [m for m in meetings.recovery.fallback_models if m not in pricing.models]
    if unpriced:
        raise ConfigInvalid(
            [
                FieldError(
                    field="recovery.fallback_models",
                    message=f"{', '.join(unpriced)} has no price in pricing.yaml, so "
                    "its cost cannot be counted",
                )
            ]
        )
    errors = [
        FieldError(
            field=f"roles.{index}.model",
            message=f"{role.model} has no price in pricing.yaml, so its cost "
            "cannot be counted",
        )
        for index, role in enumerate(roles.roles)
        if role.kind is RoleKind.LLM and role.model not in pricing.models
    ]
    if errors:
        raise ConfigInvalid(errors)


def _check_triage_model(config_dir: Path, model: BaseModel) -> None:
    assert isinstance(model, NewsWatchSettings)
    named = model.triage.model
    pricing = _current(config_dir, "pricing")
    assert isinstance(pricing, PricingConfig)
    if named is not None and named not in pricing.models:
        raise ConfigInvalid(
            [
                FieldError(
                    field="triage.model",
                    message=f"{named} has no price in pricing.yaml, so its cost "
                    "cannot be counted",
                )
            ]
        )


def _check_backend_port(config_dir: Path, name: str, model: BaseModel) -> None:
    """The page's own port must not collide with a broker gateway port."""
    backend = _other(config_dir, "backend", name, model, BackendSettings)
    broker = _other(config_dir, "broker", name, model, BrokerSettings)
    taken = {broker.readonly_port, broker.trading_port}
    if backend.port in taken:
        raise ConfigInvalid(
            [
                FieldError(
                    field="port" if name == "backend" else "readonly_port",
                    message=f"backend port {backend.port} is also a broker "
                    "gateway port",
                )
            ]
        )


def _check_scheduled_kinds(config_dir: Path, name: str, model: BaseModel) -> None:
    values, configured = read_values(config_dir, "scheduler")
    if name != "scheduler" and not configured:
        return  # no local scheduler file: the scheduler is off
    scheduler = (
        model if name == "scheduler" else SchedulerSettings.model_validate(values)
    )
    assert isinstance(scheduler, SchedulerSettings)
    if not scheduler.enabled:
        return
    meetings = _other(config_dir, "meeting", name, model, MeetingConfig)
    missing = SCHEDULED_KINDS - set(meetings.meetings)
    if missing:
        raise ConfigInvalid(
            [
                FieldError(
                    field="",
                    message=f"the scheduler needs meeting kinds {sorted(missing)}",
                )
            ]
        )


def _check_guard_offset(config_dir: Path, name: str, model: BaseModel) -> None:
    risk = _other(config_dir, "risk", name, model, RiskSettings)
    guard = _other(config_dir, "guard", name, model, GuardSettings)
    if guard.sell_offset_pct > risk.limit_price_max_deviation_pct:
        field = (
            "sell_offset_pct" if name == "guard" else "limit_price_max_deviation_pct"
        )
        raise ConfigInvalid(
            [
                FieldError(
                    field=field,
                    message=f"guard sell_offset_pct {guard.sell_offset_pct} is above "
                    f"risk limit_price_max_deviation_pct "
                    f"{risk.limit_price_max_deviation_pct}; the broker would refuse "
                    "the guard's stop-loss sells",
                )
            ]
        )


def _check_same_shape(config_dir: Path, name: str, model: BaseModel) -> None:
    """Roles and meeting kinds can be edited, not added, removed or re-kinded:
    code relies on them, e.g. the manager answers between meetings."""
    values, configured = read_values(config_dir, name)
    if not configured:
        return
    current = _model(name, values)
    if isinstance(model, RolesConfig) and isinstance(current, RolesConfig):
        before = {role.id: role.kind for role in current.roles}
        after = {role.id: role.kind for role in model.roles}
        if before != after:
            raise ConfigInvalid(
                [
                    FieldError(
                        field="",
                        message="roles cannot be added, removed or change kind",
                    )
                ]
            )
    if (
        isinstance(model, MeetingConfig)
        and isinstance(current, MeetingConfig)
        and set(model.meetings) != set(current.meetings)
    ):
        raise ConfigInvalid(
            [
                FieldError(
                    field="",
                    message="meeting kinds cannot be added or removed",
                )
            ]
        )


def _check_role_files(project_root: Path, roles: RolesConfig) -> None:
    """Prompts stay inside prompts/ and exist; skills exist in skills/."""
    prompts = (project_root / "prompts").resolve()
    errors: list[FieldError] = []
    for index, role in enumerate(roles.roles):
        if role.prompt is not None:
            path = (project_root / role.prompt).resolve()
            if not path.is_relative_to(prompts) or not path.is_file():
                errors.append(
                    FieldError(
                        field=f"roles.{index}.prompt",
                        message=f"{role.prompt} is not a file in prompts/",
                    )
                )
        errors.extend(
            FieldError(
                field=f"roles.{index}.skills",
                message=f"skill {skill} has no file in skills/",
            )
            for skill in role.skills
            if not (project_root / "skills" / f"{skill}.md").is_file()
        )
    if errors:
        raise ConfigInvalid(errors)


def validate_pair(
    project_root: Path,
    config_dir: Path,
    roles_values: dict[str, Any],
    meeting_values: dict[str, Any],
) -> tuple[RolesConfig, MeetingConfig]:
    """roles.yaml and meeting.yaml changed together (adding or deleting a role)."""
    roles = _model("roles", roles_values)
    meetings = _model("meeting", meeting_values)
    assert isinstance(roles, RolesConfig)
    assert isinstance(meetings, MeetingConfig)
    pricing = _current(config_dir, "pricing")
    assert isinstance(pricing, PricingConfig)
    _check_pair(meetings, roles, pricing)
    _check_role_files(project_root, roles)
    return roles, meetings


def validate_group(
    project_root: Path, config_dir: Path, name: str, values: dict[str, Any]
) -> BaseModel:
    """The validated model for ``values``; ConfigInvalid lists every problem."""
    model = _model(name, values)
    if name in ("meeting", "roles"):
        _check_same_shape(config_dir, name, model)
    if name in ("meeting", "roles", "pricing"):
        _check_meeting(config_dir, name, model)
    if name == "newswatch":
        _check_triage_model(config_dir, model)
    if name in ("backend", "broker"):
        _check_backend_port(config_dir, name, model)
    if isinstance(model, RolesConfig):
        _check_role_files(project_root, model)
    if name in ("meeting", "scheduler"):
        _check_scheduled_kinds(config_dir, name, model)
    if name in ("risk", "guard"):
        _check_guard_offset(config_dir, name, model)
    return model


def _expand(pattern: str, old: Any, new: Any) -> list[str]:
    """Concrete dotted paths for ``pattern``; ``*`` walks the names in either file."""
    paths = [""]
    nodes = [(old, new)]
    for part in pattern.split("."):
        next_paths: list[str] = []
        next_nodes: list[tuple[Any, Any]] = []
        for path, (o, n) in zip(paths, nodes, strict=True):
            keys: list[str] = [part]
            if part == "*":
                names: set[str] = set()
                for node in (o, n):
                    if isinstance(node, dict):
                        names.update(str(k) for k in node)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
                keys = sorted(names)
            for key in keys:
                next_paths.append(f"{path}.{key}" if path else key)
                next_nodes.append(
                    (
                        o.get(key) if isinstance(o, dict) else None,
                        n.get(key) if isinstance(n, dict) else None,
                    )
                )
        paths, nodes = next_paths, next_nodes
    return paths


def _show(value: Any) -> str:
    if isinstance(value, dict):
        return f"{len(value)} entries"  # pyright: ignore[reportUnknownArgumentType]
    if isinstance(value, (tuple, list, set, frozenset)):
        return ", ".join(str(item) for item in value)  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return str(value)


def loosenings(name: str, old: BaseModel | None, new: BaseModel) -> list[Loosening]:
    """The fields that move in the looser direction. ``old`` is None when the
    current file is invalid: then nothing proves the change is not looser, so the
    whole save needs confirmation."""
    if old is None:
        return [INVALID_FILE]
    old_dump = old.model_dump()
    new_dump = new.model_dump()
    found: list[Loosening] = []
    for pattern, rule in RULES.get(name, {}).items():
        for path in _expand(pattern, old_dump, new_dump):
            before = get_path(old_dump, path)
            after = get_path(new_dump, path)
            if before is MISSING or after is MISSING:
                continue
            if before is None or after is None:
                continue  # an unset optional value has no direction
            if rule(before, after):
                found.append(Loosening(field=path, old=_show(before), new=_show(after)))
    return found
