"""Everything a running meeting's stages need, passed explicitly."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from core.calendar import TradingCalendar
from core.clock import Clock
from core.settings import RiskSettings, UniverseSettings
from mcp_servers.data.__main__ import SERVERS
from meeting.broker_gateway import BrokerGateway
from meeting.config import (
    AttendanceConfig,
    MeetingKindConfig,
    RecoveryConfig,
    RolesConfig,
)
from meeting.costs import PricingConfig
from meeting.data_status import DataStatus
from meeting.events import EventLog
from meeting.inbox import Inbox
from meeting.llm import LlmClient
from meeting.recovery import Reason, RetryBudget
from meeting.store import MeetingStore
from meeting.toolbox import Toolbox
from strategylab.models import StrategyLabSnapshot
from trackrecord.models import TrackRecord
from universe.seed import SeedData


class TriggerNews(Protocol):
    """The news items that started a meeting, as prompt lines;
    empty for any other trigger."""

    async def lines(self, trigger: str) -> list[str]: ...


@dataclass(frozen=True)
class BriefingNote:
    """A queued news item seen from outside the news monitor."""

    score: int
    urgent_blocked: bool
    """An urgent item a gate held back; the quiet check never skips these."""
    line: str
    """The item as a quoted-data prompt line."""


class BriefingReader(Protocol):
    """News that waited for a meeting."""

    async def claim(self, meeting_id: str, trigger: str) -> list[str]:
        """Mark the waiting items as shown by this meeting; their prompt lines."""
        ...

    async def peek(self) -> list[BriefingNote]: ...


class FailureAlerts(Protocol):
    """Tells the user when a key or balance, not chance, broke a call."""

    async def provider_failed(self, provider: str | None, reason: Reason) -> None: ...


@dataclass
class MeetingContext:
    meeting_id: str
    kind: str
    kind_config: MeetingKindConfig
    roles: RolesConfig
    llm: LlmClient
    events: EventLog
    store: MeetingStore
    readonly: BrokerGateway
    """Connected to broker-readonly: account and quotes for every role."""
    trading: BrokerGateway
    """Connected to broker-trading: used by the execution stage only."""
    inbox: Inbox
    universe: UniverseSettings
    risk: RiskSettings
    allow_fractional_shares: bool
    pricing: PricingConfig
    clock: Clock
    project_root: Path
    prompt_cache: dict[str, str] = field(default_factory=dict[str, str])
    calendar: TradingCalendar = field(default_factory=TradingCalendar)
    toolbox: Toolbox = field(default_factory=lambda: Toolbox({}))
    """Data MCP clients; a role only reaches the servers its config lists."""
    market: SeedData | None = None
    """Breadth and bars for the list review's market summary."""
    attendance: AttendanceConfig = field(default_factory=AttendanceConfig)
    """Core roles and how the manager calls bench roles in."""
    lessons: dict[str, tuple[str, ...]] = field(
        default_factory=dict[str, tuple[str, ...]]
    )
    """Each role's active lessons, read once at meeting start (reflection 6.3)."""
    symbol_lessons: dict[str, tuple[str, ...]] = field(
        default_factory=dict[str, tuple[str, ...]]
    )
    """Active lessons per symbol, read once at meeting start."""
    reflection_coach: str = "coach"
    """The coach reflects outside meetings; it cannot be @mentioned in one."""
    trigger: str = ""
    """What started the meeting: schedule:<job>, manual, news:<item id>, ..."""
    trigger_news: TriggerNews | None = None
    """Reads the news items behind a news trigger."""
    briefing: BriefingReader | None = None
    """Hands the meeting the news that waited since the last one."""
    briefing_lines: list[str] = field(default_factory=list[str])
    """The news that waited, quoted as untrusted data; read at meeting start."""
    recovery: RecoveryConfig = field(default_factory=RecoveryConfig)
    """How failed role calls are retried."""
    retry_budget: RetryBudget | None = None
    """Seconds this meeting may still spend retrying; made on first use."""
    alerts: FailureAlerts | None = None
    """Where key and balance problems are reported; None sends nothing."""
    available_providers: Callable[[], frozenset[str]] | None = None
    """The providers whose key has a value; backups on others are skipped. None
    means no check (tests, fake backends)."""
    scope: str = ""
    """The running node and symbol index; prefixes event keys so a node re-run
    after a crash finds its earlier events instead of repeating them."""

    track_record: TrackRecord | None = None
    """The latest track record snapshot, read at most once per meeting."""
    track_record_loaded: bool = False
    strategy_lab: StrategyLabSnapshot | None = None
    """The latest strategy library snapshot, read at most once per meeting."""
    strategy_lab_loaded: bool = False

    data_status: DataStatus | None = None
    """The meeting-level data status card, probed once per meeting."""
    symbol_data_status: dict[str, DataStatus] = field(
        default_factory=dict[str, DataStatus]
    )
    """Each symbol's data status card, probed once per symbol."""
    timed_out_sources: set[str] = field(default_factory=set[str])
    """Symbol sources that timed out in this meeting; later symbols skip them."""
    expected_servers: tuple[str, ...] = SERVERS
    """The data servers this run starts; the meeting card flags any missing."""

    def key(self, suffix: str) -> str:
        return f"{self.scope}/{suffix}"

    @property
    def is_premarket(self) -> bool:
        """Meetings without a countdown queue orders for the open."""
        return self.kind_config.countdown_s is None
