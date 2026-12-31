"""Role and meeting configuration, and the safety rules checked at startup.

Stages are code; how a meeting strings them together is configuration. The
rules in meeting-room design 2.3 are enforced here so no configuration can let
an LLM place orders or skip the risk and reporting steps.
"""

from datetime import time
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

TRADING_MCP = "broker-trading"
TRADING_TOOLS = frozenset({"place_order", "cancel_order"})
EXECUTION_ROLE = "execution"
PREMARKET_KIND = "premarket"
"""The one meeting kind that may execute without a countdown: it queues its
orders for the open when held before it."""


class _Config(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )


class RoleKind(StrEnum):
    LLM = "llm"
    CODE = "code"


class RoleConfig(_Config):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    """Fixed role id used in meetings and @mentions."""
    display_name: str
    """Name shown on the page."""
    kind: RoleKind
    """llm roles call a model; code roles run fixed code."""
    model: str | None = None
    """The model an llm role calls."""
    prompt: str | None = None
    """Prompt file path relative to the project root."""
    mcp_servers: tuple[str, ...] = ()
    """Data tool servers this role may call; only the execution role may use
    broker-trading."""
    tools: dict[str, tuple[str, ...]] = {}
    """Optional per-server allow list; a server not named here gives all its tools."""
    skills: tuple[str, ...] = ()
    """Extra instruction files from skills/ added to the prompt."""
    description: str = ""
    """What this role does and when it helps; the manager reads it when
    choosing whom to call in."""

    @model_validator(mode="after")
    def _check_llm_fields(self) -> Self:
        if self.kind is RoleKind.LLM and (self.model is None or self.prompt is None):
            raise ValueError(f"LLM role {self.id} needs a model and a prompt")
        return self


class RolesConfig(_Config):
    roles: tuple[RoleConfig, ...]
    """Every role: its model, prompt, tools and skills."""

    @model_validator(mode="after")
    def _check_unique(self) -> Self:
        ids = [role.id for role in self.roles]
        if len(ids) != len(set(ids)):
            raise ValueError("role ids must be unique")
        return self

    def get(self, role_id: str) -> RoleConfig:
        for role in self.roles:
            if role.id == role_id:
                return role
        raise KeyError(role_id)

    def ids(self) -> frozenset[str]:
        return frozenset(role.id for role in self.roles)


class StageKind(StrEnum):
    MANAGER_OPEN = "manager_open"
    CORE_ETF = "core_etf"
    LIST_REVIEW = "list_review"
    ANALYSTS = "analysts"
    DEBATE = "debate"
    RESEARCH_MANAGER = "research_manager"
    TRADER = "trader"
    RISK_DEBATE = "risk_debate"
    PORTFOLIO_MANAGER = "portfolio_manager"
    MANAGER_REPORT = "manager_report"
    COUNTDOWN = "countdown"
    EXECUTION = "execution"
    MANAGER_FOLLOWUP = "manager_followup"
    MANAGER_CLOSE = "manager_close"

    @property
    def is_meeting_level(self) -> bool:
        """True for stages run once per meeting rather than once per symbol."""
        return self in (
            StageKind.MANAGER_OPEN,
            StageKind.CORE_ETF,
            StageKind.LIST_REVIEW,
            StageKind.MANAGER_CLOSE,
        )


SINGLE_SPEAKER_STAGES = frozenset(
    {
        StageKind.MANAGER_OPEN,
        StageKind.LIST_REVIEW,
        StageKind.RESEARCH_MANAGER,
        StageKind.TRADER,
        StageKind.PORTFOLIO_MANAGER,
        StageKind.MANAGER_REPORT,
        StageKind.MANAGER_FOLLOWUP,
        StageKind.MANAGER_CLOSE,
    }
)
"""Stages whose code speaks as their first role only."""


class StageConfig(_Config):
    kind: StageKind
    """Which coded stage runs."""
    roles: tuple[str, ...]
    """The roles that take part in this stage."""


class MeetingKindConfig(_Config):
    stages: tuple[StageConfig, ...]
    """The stages of this meeting kind, in order."""
    debate_rounds: Annotated[int, Field(ge=1)]
    """Rounds of the bull and bear debate."""
    countdown_s: int | None
    """Seconds of countdown before orders are sent; empty for no countdown."""
    llm_timeout_s: Annotated[int, Field(ge=1)]
    """Longest wait for one LLM reply, in seconds."""
    meeting_timeout_s: Annotated[int, Field(ge=1)]
    """Longest a whole meeting may run, in seconds; the rest holds."""
    inbox_checkpoints: bool = True
    """Check for user messages between stages; cannot be turned off."""
    require_grounded_reports: bool = True
    """Analysts must cite real tool results; uncited claims are dropped."""
    track_record_in_briefing: bool = True
    """Each analyst sees its own last 3 calls on the symbol, with how they
    turned out, before it writes its report."""
    list_pass_goal: Annotated[int, Field(ge=1, le=10)] = 1
    """How many symbols must get a buy or overweight before more rounds of
    choosing symbols stop; only matters with max_list_rounds above 1."""
    max_list_rounds: Annotated[int, Field(ge=1, le=5)] = 1
    """Most rounds of choosing symbols in one meeting. After a round with no
    buy, the list review picks the next symbols from the list, until one passes,
    the list is used up or this many rounds ran."""


DEFAULT_CORE: tuple[str, ...] = (
    "manager",
    "research_manager",
    "trader",
    "portfolio_manager",
    "technical_analyst",
)
BENCH_STAGES = frozenset({StageKind.ANALYSTS, StageKind.DEBATE, StageKind.RISK_DEBATE})
"""Per-symbol stages the manager may call bench roles into."""
GROUP_STAGES = frozenset({StageKind.DEBATE, StageKind.RISK_DEBATE})
"""Debates are invited as a whole group or not at all, so no side argues alone."""


class AttendanceConfig(_Config):
    core: tuple[str, ...] = DEFAULT_CORE
    """Roles at every meeting; every other role in a stage is on the bench."""
    max_analyst_invites: Annotated[int, Field(ge=0)] = 3
    """Most bench analysts the manager may call in per symbol; debates and
    pinned roles do not count."""
    dispatch_model: str | None = None
    """The model the manager uses to call roles in; empty for its own model."""
    checkpoint_timeout_s: Annotated[int, Field(ge=1, le=120)] = 15
    """Longest wait for one attendance checkpoint, whatever the meeting kind's
    llm_timeout_s says."""


class ReflectionConfig(_Config):
    """The coach's weekly review of recent meetings."""

    enabled: bool = True
    """Reflect every week while the scheduler runs; by hand it always works."""
    weekday: Annotated[int, Field(ge=0, le=6)] = 4
    """Day of the weekly reflection: 0 is Monday, 4 is Friday."""
    at: time = time(16, 30)
    """New York time after which the weekly reflection starts."""
    coach: str = "coach"
    """The LLM role that reflects; it sits in no meeting stage."""
    lookback_days: Annotated[int, Field(ge=1, le=60)] = 7
    """How many days of finished meetings the coach reviews."""
    max_interviews: Annotated[int, Field(ge=0, le=5)] = 3
    """Most roles the coach interviews in one reflection."""
    max_lessons_per_role: Annotated[int, Field(ge=1, le=10)] = 5
    """Most active lessons a role reads; a full list can only be replaced."""
    lesson_max_chars: Annotated[int, Field(ge=50, le=1000)] = 200
    """Longest lesson, in characters (lessons are English)."""
    lesson_ttl_days: Annotated[int, Field(ge=1, le=365)] = 30
    """A lesson the coach has not confirmed for this long expires."""
    prompt_growth_limit: Annotated[float, Field(ge=0, le=1)] = 0.2
    """A rewritten prompt may be at most this much longer (0.2 = 20%)."""
    use_user_feedback: bool = True
    """The coach reads the messages you sent to a role with @ (and the role's
    answer), and interviews the roles you pushed back on first."""
    feedback_max_items: Annotated[int, Field(ge=1, le=100)] = 30
    """Most user messages shown to the coach in one reflection; the newest."""
    lesson_min_sample: Annotated[int, Field(ge=0, le=200)] = 20
    """A lesson drawn from how calls turned out needs at least this many scored
    1-day calls by the role; a lesson about a process mistake needs none. 0
    turns the check off."""
    lessons_need_approval: tuple[str, ...] = ("portfolio_manager", "trader")
    """Roles whose new or replaced lessons wait for your approval on the growth
    page instead of taking effect at once (they set ratings and sizes)."""


class ProviderBreakerConfig(_Config):
    """Pause a provider that keeps failing."""

    failures: Annotated[int, Field(ge=1, le=20)] = 3
    """Provider errors in a row before calls to it are paused."""
    pause_minutes: Annotated[int, Field(ge=1, le=240)] = 15
    """How long a paused provider is skipped before one trial call."""


class RecoveryRule(_Config):
    """What to do when one kind of failure hits a role's call."""

    retries: Annotated[int, Field(ge=0, le=3)] = 1
    """Extra attempts after the first one fails for this reason."""
    wait_s: Annotated[int, Field(ge=0, le=120)] = 0
    """Seconds to wait before each extra attempt."""


class RecoveryRules(_Config):
    """Rules for the failures worth another try; the rest never retry."""

    timeout: RecoveryRule = RecoveryRule(retries=1, wait_s=0)
    """The model did not answer in time."""
    rate_limit: RecoveryRule = RecoveryRule(retries=1, wait_s=10)
    """The provider said too many requests."""
    overloaded: RecoveryRule = RecoveryRule(retries=1, wait_s=5)
    """The provider had a server error or was overloaded."""
    connection: RecoveryRule = RecoveryRule(retries=1, wait_s=2)
    """The connection to the provider failed."""
    bad_answer: RecoveryRule = RecoveryRule(retries=1, wait_s=0)
    """The answer was empty, cut off or unusable."""


class RecoveryConfig(_Config):
    """Retry failed role calls by reason and report who was missing."""

    enabled: bool = True
    """Off means a failed call marks the role absent at once, as before."""
    retry_budget_s: Annotated[int, Field(ge=0, le=600)] = 90
    """Most seconds one meeting may spend waiting and retrying in total."""
    alert_cooldown_minutes: Annotated[int, Field(ge=5, le=1440)] = 60
    """A key or balance problem on the same provider is pushed once per this."""
    rules: RecoveryRules = RecoveryRules()
    """Retries and waits for each failure reason."""
    fallback_models: Annotated[list[str], Field(max_length=4)] = []
    """Backup models, in order, tried when a role's own provider keeps failing
    (timeout, rate limit, overload, connection, paused, rejected key or empty
    balance). Each needs a price in pricing.yaml; one whose provider has no key in
    .env, or is the provider that just failed, is skipped. Empty means no backup."""


class MeetingConfig(_Config):
    meetings: dict[str, MeetingKindConfig]
    """The meeting kinds (premarket, lite, news and so on) and their stages."""
    attendance: AttendanceConfig = AttendanceConfig()
    """Who attends every meeting and how the manager calls others in."""
    reflection: ReflectionConfig = ReflectionConfig()
    """The coach's weekly reflection and the limits on what it may change."""
    provider_breaker: ProviderBreakerConfig = ProviderBreakerConfig()
    """When a failing LLM provider is paused."""
    recovery: RecoveryConfig = RecoveryConfig()
    """Retries by failure reason, and the absence report."""


def coach_problem(meeting: MeetingConfig, roles: RolesConfig) -> str | None:
    """Why reflection cannot run with these configs, or None."""
    coach = meeting.reflection.coach
    if coach not in roles.ids():
        return (
            f"no {coach} role: copy the {coach} entry from "
            "config/roles.example.yaml into config/local/roles.yaml"
        )
    if roles.get(coach).kind is not RoleKind.LLM:
        return f"the {coach} role must be an LLM role"
    for kind in meeting.meetings.values():
        for stage in kind.stages:
            if coach in stage.roles:
                return f"the {coach} role must not sit in a meeting stage"
    return None


def deletable_roles(meeting: MeetingConfig, roles: RolesConfig) -> frozenset[str]:
    """Analyst-type roles: not core, not execution, only in analysts stages."""
    other_stages = {
        role_id
        for kind in meeting.meetings.values()
        for stage in kind.stages
        if stage.kind is not StageKind.ANALYSTS
        for role_id in stage.roles
    }
    core = {*meeting.attendance.core, meeting.reflection.coach}
    return frozenset(
        role.id
        for role in roles.roles
        if role.kind is RoleKind.LLM
        and role.id not in core
        and role.id not in other_stages
    )


class UnsafeMeetingConfigError(ValueError):
    pass


def validate_meeting_safety(meeting: MeetingConfig, roles: RolesConfig) -> None:
    """Refuse to start with a configuration that breaks meeting-room design 2.3."""
    for role in roles.roles:
        for allowed in role.tools.values():
            if TRADING_TOOLS & set(allowed) and role.kind is RoleKind.LLM:
                raise UnsafeMeetingConfigError(
                    f"LLM role {role.id} lists a trading tool: "
                    f"{sorted(TRADING_TOOLS & set(allowed))}"
                )
        if TRADING_MCP in role.mcp_servers and role.id != EXECUTION_ROLE:
            raise UnsafeMeetingConfigError(
                f"only the execution role may use {TRADING_MCP}; {role.id} lists it"
            )
    if EXECUTION_ROLE in roles.ids() and roles.get(EXECUTION_ROLE).kind is not (
        RoleKind.CODE
    ):
        raise UnsafeMeetingConfigError("the execution role must be code, not an LLM")
    _validate_core(meeting.attendance, roles)
    for name, kind in meeting.meetings.items():
        _validate_kind(name, kind, roles)
        _validate_attendance(name, kind, meeting.attendance)


def _validate_core(attendance: AttendanceConfig, roles: RolesConfig) -> None:
    for role_id in attendance.core:
        if role_id not in roles.ids():
            raise UnsafeMeetingConfigError(f"core role {role_id} does not exist")
        if roles.get(role_id).kind is not RoleKind.LLM:
            raise UnsafeMeetingConfigError(f"core role {role_id} must be an LLM role")


def _validate_attendance(
    name: str, kind: MeetingKindConfig, attendance: AttendanceConfig
) -> None:
    core = set(attendance.core)
    for stage in kind.stages:
        if stage.kind in SINGLE_SPEAKER_STAGES:
            for role_id in stage.roles:
                if role_id not in core:
                    raise UnsafeMeetingConfigError(
                        f"meeting {name}: {role_id} runs stage {stage.kind} "
                        "alone, so it must be a core role"
                    )
        if stage.kind is StageKind.CORE_ETF and stage.roles[-1] not in core:
            raise UnsafeMeetingConfigError(
                f"meeting {name}: {stage.roles[-1]} decides the core_etf stage, so it "
                "must be a core role"
            )
        if stage.kind is StageKind.ANALYSTS and not core & set(stage.roles):
            raise UnsafeMeetingConfigError(
                f"meeting {name}: the analysts stage needs at least one core role"
            )


def _validate_kind(name: str, kind: MeetingKindConfig, roles: RolesConfig) -> None:
    def fail(message: str) -> None:
        raise UnsafeMeetingConfigError(f"meeting {name}: {message}")

    if not kind.inbox_checkpoints:
        fail("inbox checkpoints cannot be turned off")
    stage_kinds = [stage.kind for stage in kind.stages]
    for stage in kind.stages:
        for role_id in stage.roles:
            if role_id not in roles.ids():
                fail(f"stage {stage.kind} names unknown role {role_id}")
        if not stage.roles:
            fail(f"stage {stage.kind} needs at least one role")
        if stage.kind in SINGLE_SPEAKER_STAGES and len(stage.roles) != 1:
            fail(f"stage {stage.kind} is run by exactly one role")
        if stage.kind is not StageKind.EXECUTION:
            for role_id in stage.roles:
                if role_id in roles.ids() and roles.get(role_id).kind is RoleKind.CODE:
                    fail(
                        f"stage {stage.kind} needs LLM roles; {role_id} runs fixed code"
                    )
    for position, stage_kind in enumerate(stage_kinds):
        if stage_kind is StageKind.MANAGER_OPEN and position != 0:
            fail("manager_open must be the first stage")
        if stage_kind is StageKind.MANAGER_CLOSE and position != len(stage_kinds) - 1:
            fail("manager_close must be the last stage")
        if stage_kind is StageKind.LIST_REVIEW and [
            k for k in stage_kinds[:position] if k is not StageKind.CORE_ETF
        ] != [StageKind.MANAGER_OPEN]:
            fail("list_review must come right after manager_open")
        if stage_kind is StageKind.CORE_ETF:
            if stage_kinds[:position] != [StageKind.MANAGER_OPEN]:
                fail("core_etf must come right after manager_open")
            if len(kind.stages[position].roles) != 3:
                fail("core_etf needs three roles: for more, for less, and who decides")
            if name != PREMARKET_KIND:
                # Its order has no countdown, so it must wait for the open.
                fail("core_etf belongs in the pre-market meeting only")
    if StageKind.EXECUTION in stage_kinds:
        before = stage_kinds[: stage_kinds.index(StageKind.EXECUTION)]
        if StageKind.PORTFOLIO_MANAGER not in before:
            fail("execution needs a portfolio_manager stage before it")
        if StageKind.MANAGER_REPORT not in before:
            fail("execution needs a manager_report stage before it")
        execution_stage = kind.stages[stage_kinds.index(StageKind.EXECUTION)]
        if execution_stage.roles != (EXECUTION_ROLE,):
            fail("the execution stage must be run by the execution role alone")
        if name != PREMARKET_KIND and StageKind.COUNTDOWN not in before:
            # Only the pre-market meeting queues its orders for the
            # open; every other kind trades at once, so the user's veto window
            # must stay.
            fail(
                "a meeting that trades in market hours needs a countdown stage "
                "before execution"
            )
    if StageKind.COUNTDOWN in stage_kinds and (
        kind.countdown_s is None or kind.countdown_s <= 0
    ):
        fail("a countdown stage needs countdown_s above 0")
    if kind.countdown_s is not None and kind.countdown_s <= 0:
        fail("countdown_s must be above 0")
