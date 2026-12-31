"""Every config file the settings page shows, and how a change takes effect.

The registry is the single source of truth for three things the page needs:
which groups can be saved, which fields stay file-only on purpose (``locked``,
with a reason each) and when a change reaches the running system (``applies``,
with per-key overrides in ``key_applies``).
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from backend.settings import BackendSettings
from core.settings import BrokerSettings, RiskSettings, UniverseSettings
from guard.settings import GuardSettings
from mcp_servers.data.settings import DataSettings
from meeting.config import MeetingConfig, RolesConfig
from meeting.costs import PricingConfig
from newswatch.settings import NewsWatchSettings
from notify.settings import NotifySettings
from scheduler.settings import SchedulerSettings

type Applies = Literal[
    "immediate",
    "next_meeting",
    "next_tick",
    "restart_backend",
    "restart_broker",
    "restart_guard",
]
"""immediate: the running backend uses it from now on (the news monitor is
rebuilt in place). restart_*: the named process must be restarted."""

type LockReason = Literal[
    "secret",
    "real_money",
    "process_wiring",
    "data_location",
    "network_exposure",
    "fetch_target",
    "safety_switch",
]


@dataclass(frozen=True)
class LockedField:
    """A field the page shows read-only. It is file-only on purpose; lifting a
    lock means editing this registry, which is not recommended."""

    path: str
    """Dotted path inside the file."""
    reason: LockReason
    text: str
    """One short sentence, shown on the page."""


@dataclass(frozen=True)
class ConfigGroup:
    name: str
    model: type[BaseModel]
    editable: bool
    applies: tuple[Applies, ...]
    hidden: tuple[str, ...] = ()
    """Dotted paths never sent to the page, e.g. the broker account id. They are
    also locked, and a save keeps them as they are in the file."""
    locked: tuple[LockedField, ...] = ()
    key_applies: dict[str, Applies] = field(default_factory=dict[str, Applies])
    """Dotted paths whose change takes effect later or sooner than the group's
    ``applies``."""

    @property
    def locked_paths(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.hidden, *(f.path for f in self.locked))))


_SECRET = "Secrets stay in .env or the file; the page never shows or sets them."
_REAL_MONEY = (
    "Real-money and broker-routing choices are decided in the file and need a "
    "restart (risk and real-money decisions are config-file only)."
)
_WIRING = "Where processes find each other; a wrong value would cut the link."
_LOCATION = "A data location: moving it would hide existing data or switch a guard off."
_EXPOSURE = "Who can reach the backend; a wrong value could lock you out or expose it."
_FETCH = "A fixed fetch target; the code never fetches an address the page typed."
_SAFETY = (
    "A safety switch such as the stop file; changing it would hide the kill switch."
)


def _lock(reason: LockReason, text: str, *paths: str) -> tuple[LockedField, ...]:
    return tuple(LockedField(path, reason, text) for path in paths)


GROUPS: dict[str, ConfigGroup] = {
    group.name: group
    for group in (
        ConfigGroup("risk", RiskSettings, True, ("next_meeting", "restart_broker")),
        ConfigGroup("scheduler", SchedulerSettings, True, ("next_tick",)),
        ConfigGroup("meeting", MeetingConfig, True, ("next_meeting",)),
        ConfigGroup("roles", RolesConfig, True, ("next_meeting",)),
        ConfigGroup(
            "guard",
            GuardSettings,
            True,
            ("restart_guard",),
            locked=_lock(
                "process_wiring",
                _WIRING,
                "broker_readonly_url",
                "broker_trading_url",
            )
            + _lock("data_location", _LOCATION, "data_dir"),
        ),
        ConfigGroup(
            "universe",
            UniverseSettings,
            True,
            ("next_meeting", "restart_broker"),
        ),
        ConfigGroup("pricing", PricingConfig, True, ("next_meeting",)),
        ConfigGroup(
            "backend",
            BackendSettings,
            True,
            ("restart_backend",),
            locked=_lock("network_exposure", _EXPOSURE, "host")
            + _lock(
                "process_wiring", _WIRING, "broker_readonly_url", "broker_trading_url"
            )
            + _lock("data_location", _LOCATION, "data_dir"),
        ),
        ConfigGroup(
            "broker",
            BrokerSettings,
            True,
            ("restart_broker",),
            hidden=("moomoo.acc_id",),
            locked=_lock(
                "real_money",
                _REAL_MONEY,
                "adapter",
                "moomoo.trd_env",
                "moomoo.security_firm",
                "moomoo.host",
                "moomoo.port",
                "virtual_capital_usd",
            )
            + _lock("process_wiring", _WIRING, "readonly_port", "trading_port")
            + _lock("data_location", _LOCATION, "db_path")
            + _lock("safety_switch", _SAFETY, "stop_file"),
        ),
        ConfigGroup(
            "data",
            DataSettings,
            True,
            ("restart_backend",),
            locked=_lock(
                "process_wiring",
                _WIRING,
                "moomoo_host",
                "moomoo_port",
                "broker_readonly_url",
            )
            + _lock("fetch_target", _FETCH, "breadth_detail_url", "breadth_summary_url")
            + _lock("data_location", _LOCATION, "cache_dir"),
        ),
        ConfigGroup(
            "newswatch",
            NewsWatchSettings,
            True,
            ("immediate",),
            hidden=("contact",),
            locked=_lock("secret", _SECRET, "contact"),
            key_applies={"enabled": "restart_backend"},
        ),
        ConfigGroup("notify", NotifySettings, True, ("immediate",)),
    )
}


def local_path(config_dir: Path, name: str) -> Path:
    return config_dir / "local" / f"{name}.yaml"


def example_path(config_dir: Path, name: str) -> Path:
    return config_dir / f"{name}.example.yaml"
