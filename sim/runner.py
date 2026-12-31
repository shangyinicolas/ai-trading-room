"""Run the whole system over simulated trading days.

Everything runs in one process on a shared simulated clock: the scheduler,
meetings driven by the rule-based LLM, the fake broker behind its MCP
servers, and the guard. Each day steps through the pre-market meeting, the
release at the open, three intraday price moves and the close; afterwards a
set of invariants is checked and a report is built. No LLM API is called.
"""

import asyncio
import logging
from collections.abc import Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from mcp.client import Client
from pydantic import BaseModel

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, FixedClock
from core.domain import OrderStatus, Side
from core.settings import (
    BrokerSettings,
    ConfigMissingError,
    FakeBrokerSettings,
    RiskSettings,
    UniverseSettings,
    load_example_settings,
    load_settings,
)
from guard.broker import McpGuardBroker
from guard.service import Guard
from guard.settings import GuardSettings
from guard.store import GuardStore
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.server import build_readonly_server, build_trading_server
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from mcp_servers.data.launch import ClientRisk
from mcp_servers.data.servers import build_risk_status_server
from meeting.broker_gateway import McpBrokerGateway
from meeting.config import MeetingConfig, RolesConfig
from meeting.costs import PricingConfig
from meeting.events import EventLog, EventType
from meeting.graph import release_queued_orders
from meeting.runner import MeetingRunner
from meeting.store import MeetingStatus, MeetingStore, QueuedOrderStatus
from notify.models import Notice
from scheduler.market import McpMarketData
from scheduler.service import Scheduler
from scheduler.settings import SchedulerSettings
from sim.checks import (
    LedgerFill,
    duplicate_decisions,
    ledger_violations,
    still_open,
)
from sim.data import SimData, open_sim_data
from sim.history import History, Phase
from sim.rule_llm import RuleLlm
from universe.seed import build_seed

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
_INTRADAY: tuple[Phase, ...] = ("mid1", "mid2", "close")
_TOLERANCE = Decimal("0.01")


def load_config[T: BaseModel](
    model: type[T], name: str, config_dir: Path = CONFIG_DIR
) -> tuple[T, str]:
    """The owner's config/local file when there is one, else the example."""
    try:
        return load_settings(model, name, config_dir), "local"
    except ConfigMissingError:
        return load_example_settings(model, name, config_dir), "example"


@dataclass(frozen=True)
class SimConfig:
    days: int
    chaos: float = 0
    seed: int = 0
    restart_on_day: int | None = None
    """1-based day whose pre-market meeting is interrupted and resumed."""
    gateway_outage_on_day: int | None = None
    """1-based day on which the guard cannot reach the broker gateway."""
    initial_cash_usd: Decimal = Decimal(10000)
    wait_timeout_s: float = 120


@dataclass(frozen=True)
class MeetingRow:
    meeting_id: str
    kind: str
    symbols: tuple[str, ...]
    status: str


@dataclass(frozen=True)
class OrderRow:
    symbol: str
    side: str
    qty: Decimal
    status: str
    source: str
    rejections: tuple[str, ...]


@dataclass(frozen=True)
class FillRow:
    symbol: str
    side: str
    qty: Decimal
    price_usd: Decimal


@dataclass
class DayReport:
    day: date
    meetings: list[MeetingRow] = field(default_factory=list[MeetingRow])
    orders: list[OrderRow] = field(default_factory=list[OrderRow])
    fills: list[FillRow] = field(default_factory=list[FillRow])
    equity_usd: Decimal = Decimal(0)
    cash_usd: Decimal = Decimal(0)
    positions: dict[str, Decimal] = field(default_factory=dict[str, Decimal])
    errors: int = 0
    notes: list[str] = field(default_factory=list[str])
    notice_kinds: list[str] = field(default_factory=list[str])


@dataclass
class SimReport:
    days: list[DayReport]
    violations: list[str]
    notices: list[str]
    start_equity_usd: Decimal
    configs: dict[str, str] = field(default_factory=dict[str, str])

    def to_markdown(self) -> str:
        last = self.days[-1] if self.days else None
        lines = [
            "# Simulation report",
            "",
            f"Days: {len(self.days)}"
            + (f" ({self.days[0].day} to {last.day})" if last else ""),
            f"Equity: {self.start_equity_usd} -> "
            f"{last.equity_usd if last else '-'} USD",
            "Violations: "
            + ("none" if not self.violations else str(len(self.violations))),
            "Configs: "
            + ", ".join(f"{name} ({source})" for name, source in self.configs.items()),
            "",
        ]
        lines += [f"- VIOLATION: {v}" for v in self.violations]
        for day in self.days:
            lines += ["", f"## {day.day}", ""]
            for m in day.meetings:
                lines.append(
                    f"- meeting {m.kind} {m.meeting_id}: "
                    f"{', '.join(m.symbols) or '-'} ({m.status})"
                )
            for o in day.orders:
                why = f" [{', '.join(o.rejections)}]" if o.rejections else ""
                lines.append(
                    f"- order {o.source} {o.side} {o.qty} {o.symbol}: {o.status}{why}"
                )
            for f in day.fills:
                lines.append(f"- fill {f.side} {f.qty} {f.symbol} @ {f.price_usd}")
            held = ", ".join(f"{s} {q}" for s, q in day.positions.items()) or "none"
            lines.append(
                f"- close: equity {day.equity_usd}, cash {day.cash_usd}, "
                f"holdings {held}, error events {day.errors}"
            )
            lines += [f"- note: {n}" for n in day.notes]
            if day.notice_kinds:
                lines.append(f"- pushes: {', '.join(day.notice_kinds)}")
        if self.notices:
            lines += ["", "## Pushes", ""] + [f"- {n}" for n in self.notices]
        return "\n".join(lines) + "\n"


class _Inbox:
    def __init__(self) -> None:
        self.notices: list[Notice] = []

    async def send(self, notice: Notice) -> bool:
        self.notices.append(notice)
        return True


class _DownBroker:
    """The guard's view of a gateway that does not answer."""

    async def _down(self, *args: object) -> object:
        raise ConnectionError("simulated gateway outage")

    holdings = risk_flags = orders = atr = sell = cancel = _down


@dataclass
class _World:
    history: History
    universe: UniverseSettings
    clock: FixedClock
    adapter: FakeAdapter
    broker: BrokerService
    trading_store: TradingStore
    store: MeetingStore
    events: EventLog
    runner: MeetingRunner
    scheduler: Scheduler
    guard: Guard
    guard_broker: McpGuardBroker
    readonly: McpBrokerGateway
    trading: McpBrokerGateway
    inbox: _Inbox
    runner_args: dict[str, object]
    llm: RuleLlm
    initial_cash_usd: Decimal
    configs: dict[str, str]


async def simulate(
    history: History,
    config: SimConfig,
    workdir: Path,
    *,
    universe: UniverseSettings | None = None,
) -> SimReport:
    universe = universe or load_example_settings(
        UniverseSettings, "universe", CONFIG_DIR
    )
    days = history.trading_days()
    if len(days) <= config.days:
        raise ValueError(f"history has {len(days)} days; need more than {config.days}")
    sim_days = days[-config.days :]
    await asyncio.to_thread(workdir.mkdir, parents=True, exist_ok=True)
    async with AsyncExitStack() as stack:
        world = await _build(stack, history, universe, config, workdir, sim_days[0])

        async def close_runner() -> None:
            await world.runner.close()

        stack.push_async_callback(close_runner)
        start_equity = (await world.readonly.get_account()).equity_usd
        reports: list[DayReport] = []
        violations: list[str] = []
        for number, day in enumerate(sim_days, start=1):
            report = DayReport(day=day)
            seen = len(world.inbox.notices)
            await _run_day(world, config, number, day, report, violations)
            report.notice_kinds = [n.kind.value for n in world.inbox.notices[seen:]]
            reports.append(report)
        violations += await _final_checks(world)
        violations += _drill_checks(config, reports)
        notices = [f"{n.kind.value}: {n.title}" for n in world.inbox.notices]
    return SimReport(reports, violations, notices, start_equity, world.configs)


async def _build(
    stack: AsyncExitStack,
    history: History,
    universe: UniverseSettings,
    config: SimConfig,
    workdir: Path,
    first_day: date,
) -> _World:
    history.set_moment(first_day, "premarket")
    clock = FixedClock(history.now())
    configs: dict[str, str] = {}

    def load[T: BaseModel](model: type[T], name: str) -> T:
        settings, configs[name] = load_config(model, name)
        return settings

    risk = load(RiskSettings, "risk")
    broker_settings = load(BrokerSettings, "broker")
    fake = FakeBrokerSettings(initial_cash_usd=config.initial_cash_usd, quotes_usd={})
    adapter = FakeAdapter(fake, clock)
    trading_store = await TradingStore.open(workdir / "trading.db")
    stack.push_async_callback(trading_store.close)
    broker = BrokerService(
        adapter=adapter,
        store=trading_store,
        calendar=TradingCalendar(),
        clock=clock,
        universe=universe,
        risk=risk,
        broker=broker_settings.model_copy(update={"fake": fake}),
        stop_file=workdir / "STOP",
    )
    readonly_client = await stack.enter_async_context(
        Client(build_readonly_server(broker))
    )
    trading_client = await stack.enter_async_context(
        Client(build_trading_server(broker))
    )
    data = SimData(history, inject_news=config.chaos > 0)
    clients = await open_sim_data(stack, data)
    clients["risk-status"] = await stack.enter_async_context(
        Client(build_risk_status_server(ClientRisk(readonly_client)))
    )
    store = await MeetingStore.open(workdir / "meetings.db")
    stack.push_async_callback(store.close)
    events = EventLog(store, clock)
    meetings = load(MeetingConfig, "meeting")
    lite = meetings.meetings["lite"].model_copy(update={"countdown_s": 1})
    meetings = meetings.model_copy(
        update={"meetings": {**meetings.meetings, "lite": lite}}
    )
    readonly = McpBrokerGateway(readonly_client)
    trading = McpBrokerGateway(trading_client)
    market = McpMarketData(clients["market-data"])
    from meeting.toolbox import Toolbox

    llm = RuleLlm(history, universe, chaos=config.chaos, seed=config.seed)
    runner_args: dict[str, object] = {
        "store": store,
        "events": events,
        "checkpoint_path": workdir / "checkpoints.db",
        "llm": llm,
        "readonly": readonly,
        "trading": trading,
        "roles": load(RolesConfig, "roles"),
        "meetings": meetings,
        "universe": universe,
        "risk": risk,
        "allow_fractional_shares": broker_settings.allow_fractional_shares,
        "pricing": load(PricingConfig, "pricing"),
        "clock": clock,
        "project_root": PROJECT_ROOT,
        "toolbox": Toolbox(clients),
        "market": market,
        "expected_servers": tuple(clients),
    }
    runner = MeetingRunner(**runner_args)  # type: ignore[arg-type]
    inbox = _Inbox()
    scheduler_settings = load(SchedulerSettings, "scheduler").model_copy(
        update={"enabled": True}
    )

    world_box: list[_World] = []

    async def release(meeting_id: str, _wait_for_quotes: bool) -> int:
        world = world_box[0]
        return len(
            await release_queued_orders(
                store,
                events,
                world.trading,
                meeting_id,
                reprice_max_gap_pct=scheduler_settings.reprice_max_gap_pct,
            )
        )

    scheduler = Scheduler(
        settings=scheduler_settings,
        runner=runner,
        store=store,
        readonly=readonly,
        market=market,
        universe=universe,
        calendar=TradingCalendar(),
        clock=clock,
        release_orders=release,
        notifier=inbox,
    )
    guard_store = await GuardStore.open(workdir / "guard.db")
    stack.push_async_callback(guard_store.close)
    guard_broker = McpGuardBroker(
        readonly_client, trading_client, clients["market-data"]
    )
    guard = Guard(
        settings=load(GuardSettings, "guard"),
        broker=guard_broker,
        store=guard_store,
        notifier=inbox,
        calendar=TradingCalendar(),
        clock=clock,
        inverse=set(universe.inverse_etfs),
    )
    world = _World(
        history=history,
        universe=universe,
        clock=clock,
        adapter=adapter,
        broker=broker,
        trading_store=trading_store,
        store=store,
        events=events,
        runner=runner,
        scheduler=scheduler,
        guard=guard,
        guard_broker=guard_broker,
        readonly=readonly,
        trading=trading,
        inbox=inbox,
        runner_args=runner_args,
        llm=llm,
        initial_cash_usd=config.initial_cash_usd,
        configs=configs,
    )
    world_box.append(world)
    seed = await build_seed(universe, market)
    if seed.entries:
        await store.seed_list(seed.entries, clock.now())
    return world


def _move(
    world: _World, day: date, phase: Phase, violations: list[str] | None = None
) -> None:
    """Move prices and the clock; no meeting may still be deciding."""
    if violations is not None:
        for meeting_id in world.runner.running_ids():
            violations.append(
                f"{day} {phase}: meeting {meeting_id} still running when the clock "
                "moved"
            )
    world.history.set_moment(day, phase)
    world.clock.set(world.history.now())
    for symbol in world.history.symbols:
        price = world.history.price(symbol)
        if price is not None:
            world.adapter.set_quote(symbol, price, world.clock.now())


async def _wait_meetings(world: _World, config: SimConfig, report: DayReport) -> None:
    """Wait for every running meeting; one that hangs is cancelled by the
    timeout and later reported as unfinished."""
    running = await world.store.list_meetings(100, status=MeetingStatus.RUNNING)
    for meeting in running:
        if not world.runner.is_running(meeting.meeting_id):
            continue
        try:
            async with asyncio.timeout(config.wait_timeout_s):
                await world.runner.wait(meeting.meeting_id)
        except TimeoutError:
            report.notes.append(f"meeting {meeting.meeting_id} timed out in the sim")
        except Exception as error:
            report.notes.append(f"meeting {meeting.meeting_id} raised {error!r}")


async def _guard_round(world: _World, config: SimConfig, number: int) -> None:
    if config.gateway_outage_on_day == number:
        world.guard.connect(_DownBroker())  # type: ignore[arg-type]
    else:
        world.guard.connect(world.guard_broker)
    try:
        await world.guard.tick()
    except Exception as error:
        logger.info("guard round failed: %s", error)
        await world.guard.connection_failed()


async def _restart_runner(world: _World) -> list[str]:
    """Drop the runner once a meeting reaches its first trade decision,
    then resume from the checkpoints."""
    try:
        async with asyncio.timeout(30):
            await world.llm.decision_seen.wait()
    except TimeoutError:
        return []
    await world.runner.close()
    runner = MeetingRunner(**world.runner_args)  # type: ignore[arg-type]
    world.runner = runner
    world.scheduler.runner = runner
    return await runner.resume_unfinished()


async def _run_day(
    world: _World,
    config: SimConfig,
    number: int,
    day: date,
    report: DayReport,
    violations: list[str],
) -> None:
    _move(world, day, "premarket", violations)
    if config.restart_on_day == number:
        world.llm.decision_seen.clear()
    await world.scheduler.tick()
    if config.restart_on_day == number:
        resumed = await _restart_runner(world)
        report.notes.append(f"runner restarted; resumed {', '.join(resumed) or 'none'}")
    await _wait_meetings(world, config, report)
    _move(world, day, "open", violations)
    await world.broker.sync_orders()
    await world.scheduler.tick()
    await _wait_meetings(world, config, report)  # a gap at the open starts lite
    await world.broker.sync_orders()
    await _guard_round(world, config, number)
    for phase in _INTRADAY:
        _move(world, day, phase, violations)
        await world.broker.sync_orders()
        await world.scheduler.tick()
        await _wait_meetings(world, config, report)
        await world.broker.sync_orders()
        await _guard_round(world, config, number)
        await world.broker.sync_orders()
    await world.broker.get_risk_status()
    # 16:05: the release window has passed; anything still queued is cancelled.
    world.clock.set(
        datetime.combine(day, datetime.min.time(), NEW_YORK).replace(hour=16, minute=5)
    )
    await world.scheduler.tick()
    await world.broker.sync_orders()  # DAY orders left unfilled expire now
    await _record_day(world, day, report, violations)


async def _record_day(
    world: _World, day: date, report: DayReport, violations: list[str]
) -> None:
    calendar = TradingCalendar()
    for meeting in await world.store.list_meetings(200):
        if calendar.ny_date(meeting.started_at) != day:
            continue
        report.meetings.append(
            MeetingRow(
                meeting.meeting_id,
                meeting.kind,
                meeting.symbols,
                meeting.status.value,
            )
        )
        events = await world.store.events(meeting.meeting_id)
        report.errors += sum(1 for e in events if e.type is EventType.ERROR)
        stages = [e.content.get("stage") for e in events if e.type is EventType.STATUS]
        if meeting.status is MeetingStatus.RUNNING:
            violations.append(f"{day}: meeting {meeting.meeting_id} did not finish")
        elif "manager_open" not in stages or "manager_close" not in stages:
            violations.append(
                f"{day}: meeting {meeting.meeting_id} lacks an opening or a close"
            )
        for queued in await world.store.queued_orders(meeting.meeting_id):
            if queued.status is QueuedOrderStatus.QUEUED:
                violations.append(
                    f"{day}: {queued.symbol} from {meeting.meeting_id} still queued "
                    "after the close"
                )
    report.meetings.reverse()
    for order in await world.broker.list_orders():
        if calendar.ny_date(order.created_at) != day:
            continue
        codes = tuple(r.code.value for r in order.rejections)
        report.orders.append(
            OrderRow(
                order.symbol,
                order.side.value,
                order.qty,
                order.status.value,
                order.source.value,
                codes,
            )
        )
        if still_open(order.status.value):
            violations.append(f"{day}: {order.symbol} order still open after the close")
        if order.status is OrderStatus.REJECTED and not codes:
            violations.append(f"{day}: rejected {order.symbol} order has no reason")
        bought = order.side is Side.BUY and order.status is OrderStatus.FILLED
        if bought and not world.universe.is_buyable(order.symbol):
            violations.append(f"{day}: bought {order.symbol} outside the pool")
        for fill in await world.trading_store.list_fills(order.order_id):
            report.fills.append(
                FillRow(order.symbol, order.side.value, fill.qty, fill.price_usd)
            )
    account = await world.readonly.get_account()
    fills = [
        LedgerFill(order.side.value, order.symbol, fill.qty, fill.price_usd)
        for order in await world.broker.list_orders()
        for fill in await world.trading_store.list_fills(order.order_id)
    ]
    violations += [
        f"{day}: {problem}"
        for problem in ledger_violations(
            world.initial_cash_usd,
            fills,
            account.cash_usd,
            {p.symbol: p.qty for p in account.positions},
        )
    ]
    report.equity_usd = account.equity_usd
    report.cash_usd = account.cash_usd
    report.positions = {p.symbol: p.qty for p in account.positions}
    if account.cash_usd < 0:
        violations.append(f"{day}: cash is negative ({account.cash_usd})")
    marked = account.cash_usd
    for position in account.positions:
        if position.qty < 0:
            violations.append(f"{day}: negative position in {position.symbol}")
        close = world.history.close(position.symbol, day)
        if close is None:
            violations.append(f"{day}: no close for held {position.symbol}")
            continue
        marked += position.qty * close
    if abs(marked - account.equity_usd) > _TOLERANCE:
        violations.append(
            f"{day}: equity {account.equity_usd} != cash plus holdings at the "
            f"close {marked}"
        )


async def _final_checks(world: _World) -> list[str]:
    usd, _ = await world.store.llm_cost_totals()
    problems = [] if usd == 0 else [f"LLM cost was {usd} USD, expected 0"]
    orders = [
        (order.decision_id, order.status.value)
        for order in await world.broker.list_orders()
    ]
    problems += [
        f"decision {decision} was sent more than once"
        for decision in duplicate_decisions(orders)
    ]
    return problems


def _drill_checks(config: SimConfig, days: list[DayReport]) -> list[str]:
    """A fault drill that did not happen is a failure, not a pass."""
    problems: list[str] = []
    restart = config.restart_on_day
    if restart is not None and restart <= len(days):
        notes = days[restart - 1].notes
        resumed = [n for n in notes if n.startswith("runner restarted; resumed ")]
        if not resumed or resumed[0].endswith("resumed none"):
            problems.append(f"day {restart}: the restart drill resumed no meeting")
    outage = config.gateway_outage_on_day
    if outage is not None and outage <= len(days):
        if "connection-lost" not in days[outage - 1].notice_kinds:
            problems.append(f"day {outage}: the guard never reported the outage")
        restored = days[outage].notice_kinds if outage < len(days) else None
        if restored is not None and "connection-restored" not in restored:
            problems.append(f"day {outage + 1}: the guard never reported recovery")
    return problems


def summary(report: SimReport) -> Sequence[str]:
    orders = [o for d in report.days for o in d.orders]
    filled = sum(1 for o in orders if o.status == "filled")
    rejected = sum(1 for o in orders if o.status == "rejected")
    meetings = sum(len(d.meetings) for d in report.days)
    last = report.days[-1] if report.days else None
    return [
        f"days {len(report.days)}, meetings {meetings}, orders {len(orders)} "
        f"(filled {filled}, rejected {rejected})",
        f"equity {report.start_equity_usd} -> {last.equity_usd if last else '-'} USD",
        f"violations: {len(report.violations) or 'none'}",
    ]
