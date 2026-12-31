"""A full meeting environment for tests: stores, fake broker over MCP, fake LLM."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import Rating
from core.settings import (
    BrokerSettings,
    RiskSettings,
    UniverseSettings,
    load_example_settings,
)
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.server import build_readonly_server, build_trading_server
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from meeting.broker_gateway import McpBrokerGateway
from meeting.config import MeetingConfig, MeetingKindConfig, RolesConfig
from meeting.context import MeetingContext
from meeting.costs import PricingConfig
from meeting.decisions import ManagerRouting, TradeDecision, hold_decision
from meeting.events import Event, EventLog, EventType
from meeting.fake_llm import FakeLlm
from meeting.graph import build_meeting_graph, initial_state
from meeting.grounding import AnalystReport
from meeting.inbox import Inbox
from meeting.llm import LlmRequest
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from meeting.toolbox import Toolbox
from tests.broker.conftest import NOW

BEFORE_OPEN = datetime(2026, 11, 18, 13, 45, tzinfo=UTC)
"""8:45 in New York: pre-market meetings queue their orders."""

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"


def fake_llm(delay_s: float = 0, **script: list[object]) -> FakeLlm:
    """A FakeLlm whose structured defaults are Hold decisions and plain notes."""
    llm = FakeLlm(script, delay_s=delay_s)  # type: ignore[arg-type]
    llm.set_default(
        TradeDecision,
        lambda request: hold_decision(request.symbol or "?", "default fake answer"),
    )
    llm.set_default(ManagerRouting, lambda request: ManagerRouting(action="note"))
    llm.set_default(
        AnalystReport,
        lambda request: AnalystReport(view="neutral", claims=[], data_gaps=["fake"]),
    )
    return llm


def buy(symbol: str, weight: str = "0.20") -> TradeDecision:
    return TradeDecision(
        symbol=symbol,
        rating=Rating.BUY,
        target_weight_pct=weight,
        rationale="scripted buy",
        confidence="0.7",
    )


def default_request(role_id: str) -> LlmRequest:
    return LlmRequest(role_id=role_id, model="m", system="", messages=[])


@dataclass
class Harness:
    tmp_path: Path
    clock: FixedClock
    store: MeetingStore
    events: EventLog
    broker: BrokerService
    adapter: FakeAdapter
    readonly: McpBrokerGateway
    trading: McpBrokerGateway
    roles: RolesConfig
    meetings: MeetingConfig
    universe: UniverseSettings
    risk: RiskSettings
    pricing: PricingConfig

    def context(
        self,
        meeting_id: str,
        kind: str,
        llm: FakeLlm,
        inbox: Inbox | None = None,
        kind_config: MeetingKindConfig | None = None,
        toolbox: Toolbox | None = None,
    ) -> MeetingContext:
        return MeetingContext(
            meeting_id=meeting_id,
            kind=kind,
            kind_config=kind_config or self.meetings.meetings[kind],
            roles=self.roles,
            attendance=self.meetings.attendance,
            llm=llm,
            events=self.events,
            store=self.store,
            readonly=self.readonly,
            trading=self.trading,
            inbox=inbox or Inbox(),
            universe=self.universe,
            risk=self.risk,
            allow_fractional_shares=False,
            pricing=self.pricing,
            clock=self.clock,
            project_root=REPO_ROOT,
            toolbox=toolbox or Toolbox({}),
        )

    async def run(
        self,
        ctx: MeetingContext,
        symbols: list[str],
        checkpoint_db: Path | None = None,
    ) -> list[Event]:
        await self.store.create_meeting(
            MeetingRecord(
                meeting_id=ctx.meeting_id,
                kind=ctx.kind,
                trigger="test",
                symbols=tuple(symbols),
                status=MeetingStatus.RUNNING,
                started_at=self.clock.now(),
                ended_at=None,
            )
        )
        path = checkpoint_db or self.tmp_path / "checkpoints.db"
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            graph = build_meeting_graph(ctx).compile(checkpointer=saver)
            await graph.ainvoke(
                initial_state(ctx.meeting_id, symbols),
                {"configurable": {"thread_id": ctx.meeting_id}},
            )
        return await self.store.events(ctx.meeting_id)


def _ungrounded(meetings: MeetingConfig) -> MeetingConfig:
    """Flow tests run without data tools; grounding tests switch it back on."""
    kinds = {
        name: kind.model_copy(update={"require_grounded_reports": False})
        for name, kind in meetings.meetings.items()
    }
    return meetings.model_copy(update={"meetings": kinds})


@asynccontextmanager
async def meeting_harness(tmp_path: Path) -> AsyncIterator[Harness]:
    """Open inside the test body: MCP clients cannot live in async fixtures."""
    broker_settings = load_example_settings(BrokerSettings, "broker", CONFIG_DIR)
    universe = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    risk = load_example_settings(RiskSettings, "risk", CONFIG_DIR)
    assert broker_settings.fake is not None
    clock = FixedClock(NOW)
    trading_store = await TradingStore.open(tmp_path / "trading.db")
    adapter = FakeAdapter(broker_settings.fake, clock)
    broker = BrokerService(
        adapter=adapter,
        store=trading_store,
        calendar=TradingCalendar(),
        clock=clock,
        universe=universe,
        risk=risk,
        broker=broker_settings,
        stop_file=tmp_path / "STOP",
    )
    store = await MeetingStore.open(tmp_path / "meetings.db")
    try:
        async with (
            Client(build_readonly_server(broker)) as readonly_client,
            Client(build_trading_server(broker)) as trading_client,
        ):
            yield Harness(
                tmp_path=tmp_path,
                clock=clock,
                store=store,
                events=EventLog(store, clock),
                broker=broker,
                adapter=adapter,
                readonly=McpBrokerGateway(readonly_client),
                trading=McpBrokerGateway(trading_client),
                roles=load_example_settings(RolesConfig, "roles", CONFIG_DIR),
                meetings=_ungrounded(
                    load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
                ),
                universe=universe,
                risk=risk,
                pricing=load_example_settings(PricingConfig, "pricing", CONFIG_DIR),
            )
    finally:
        await store.close()
        await trading_store.close()


def senders(events: list[Event], *types: EventType) -> list[str]:
    wanted = types or (EventType.SPEECH, EventType.DECISION, EventType.ORDER_STATUS)
    return [e.sender for e in events if e.type in wanted]


def of_type(events: list[Event], event_type: EventType) -> list[Event]:
    return [e for e in events if e.type is event_type]


ZERO = Decimal(0)
