"""Starts, resumes and talks to meetings.

Each meeting runs as a background task over a checkpointed LangGraph whose
thread id is the meeting id, so a crashed backend can pick it up where it
stopped.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from mcp.client import Client

from core.clock import Clock
from core.settings import RiskSettings, UniverseSettings
from mcp_servers.data.__main__ import SERVERS
from meeting.breaker import ProviderBreakers
from meeting.broker_gateway import BrokerGateway, BrokerGatewayError
from meeting.config import MeetingConfig, RolesConfig
from meeting.context import (
    BriefingReader,
    FailureAlerts,
    MeetingContext,
    TriggerNews,
)
from meeting.costs import PricingConfig
from meeting.events import SYSTEM, USER, EventLog, EventType
from meeting.graph import build_meeting_graph, initial_state
from meeting.inbox import ChangeConfirmation, Inbox, UserMessage
from meeting.inbox_handling import apply_message_to_finished_meeting
from meeting.llm import BookFailedUsage, LlmClient, LlmRequest
from meeting.news_check import NEWS_CHECK, NEWS_CHECK_INSTRUCTION, NewsCheckVerdict
from meeting.prompts import role_system_prompt, warm_prompts
from meeting.quiet import QUIET_CHECK, QUIET_INSTRUCTION, QuietVerdict
from meeting.stages import (
    MANAGER,
    ask_structured,
    ask_text,
    load_briefing,
    record_usage,
)
from meeting.status_card import meeting_card
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from meeting.time_context import time_context
from meeting.toolbox import Toolbox
from universe.seed import SeedData

logger = logging.getLogger(__name__)

MANAGER_QA = "manager-qa"

type FinishedHook = Callable[[str, str], Awaitable[None]]
"""Called with a meeting id and how it ended: "finished", "timeout" (finished
after hitting its time limit), "failed" or "interrupted". Must not raise."""


class MeetingRunner:
    def __init__(
        self,
        *,
        store: MeetingStore,
        events: EventLog,
        checkpoint_path: Path,
        llm: LlmClient,
        readonly: BrokerGateway,
        trading: BrokerGateway,
        roles: RolesConfig,
        meetings: MeetingConfig,
        universe: UniverseSettings,
        risk: RiskSettings,
        allow_fractional_shares: bool,
        pricing: PricingConfig,
        clock: Clock,
        project_root: Path,
        toolbox: Toolbox | None = None,
        market: SeedData | None = None,
        breakers: ProviderBreakers | None = None,
        trigger_news: TriggerNews | None = None,
        briefing: BriefingReader | None = None,
        on_finished: FinishedHook | None = None,
        alerts: FailureAlerts | None = None,
        available_providers: Callable[[], frozenset[str]] | None = None,
        expected_servers: tuple[str, ...] = SERVERS,
    ) -> None:
        self._expected_servers = expected_servers
        self._available_providers = available_providers
        self._alerts = alerts
        self._on_finished = on_finished
        self._store = store
        self._briefing = briefing
        self._trigger_news = trigger_news
        self._breakers = breakers
        self._market = market
        self._events = events
        self._checkpoint_path = checkpoint_path
        self._llm = llm
        self._readonly = readonly
        self._trading = trading
        self._roles = roles
        self._meetings = meetings
        self._universe = universe
        self._risk = risk
        self._allow_fractional = allow_fractional_shares
        self._pricing = pricing
        self._clock = clock
        self._project_root = project_root
        self._toolbox = toolbox or Toolbox({})
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._contexts: dict[str, MeetingContext] = {}

    def _context(self, meeting_id: str, kind: str, trigger: str = "") -> MeetingContext:
        ctx = self._bare_context(meeting_id, kind, trigger)
        # A paid answer that cannot be used still counts.
        ctx.llm = BookFailedUsage(ctx.llm, partial(record_usage, ctx))
        return ctx

    def _bare_context(self, meeting_id: str, kind: str, trigger: str) -> MeetingContext:
        return MeetingContext(
            meeting_id=meeting_id,
            kind=kind,
            trigger=trigger,
            trigger_news=self._trigger_news,
            briefing=self._briefing,
            kind_config=self._meetings.meetings[kind],
            attendance=self._meetings.attendance,
            reflection_coach=self._meetings.reflection.coach,
            roles=self._roles,
            llm=self._llm,
            events=self._events,
            store=self._store,
            readonly=self._readonly,
            trading=self._trading,
            inbox=Inbox(),
            universe=self._universe,
            risk=self._risk,
            allow_fractional_shares=self._allow_fractional,
            pricing=self._pricing,
            clock=self._clock,
            project_root=self._project_root,
            toolbox=self._toolbox,
            market=self._market,
            recovery=self._meetings.recovery,
            alerts=self._alerts,
            available_providers=self._available_providers,
            expected_servers=self._expected_servers,
        )

    def update_config(
        self,
        *,
        roles: RolesConfig | None = None,
        meetings: MeetingConfig | None = None,
        risk: RiskSettings | None = None,
        universe: UniverseSettings | None = None,
        pricing: PricingConfig | None = None,
    ) -> None:
        """Configs saved on the settings page (only those given change); meetings
        already started keep the configs in their context."""
        if roles is not None:
            self._roles = roles
        if meetings is not None:
            self._meetings = meetings
        if risk is not None:
            self._risk = risk
        if universe is not None:
            self._universe = universe
        if pricing is not None:
            self._pricing = pricing

    @property
    def meeting_kinds(self) -> frozenset[str]:
        """The meeting kinds new meetings can start as."""
        return frozenset(self._meetings.meetings)

    @property
    def data_servers(self) -> tuple[str, ...]:
        """Names of the data MCP servers meetings can call."""
        return self._toolbox.servers

    def toolbox_client(self, server: str) -> Client:
        return self._toolbox.client(server)

    async def start(self, kind: str, symbols: list[str], trigger: str) -> str:
        """Create and start a meeting in the background; returns its id."""
        if kind not in self._meetings.meetings:
            raise KeyError(f"unknown meeting kind {kind}")
        meeting_id = uuid.uuid4().hex[:12]
        await self._store.create_meeting(
            MeetingRecord(
                meeting_id=meeting_id,
                kind=kind,
                trigger=trigger,
                symbols=tuple(symbols),
                status=MeetingStatus.RUNNING,
                started_at=self._clock.now(),
                ended_at=None,
            )
        )
        self._launch(meeting_id, kind, symbols, trigger, is_resume=False)
        return meeting_id

    async def _record(self, meeting_id: str, message: UserMessage) -> UserMessage:
        """Write the USER_MESSAGE event now, so no message can vanish unseen."""
        recorded = await self._events.append(
            meeting_id,
            USER,
            EventType.USER_MESSAGE,
            {
                "text": message.text,
                "mention": message.mention,
                **(
                    {"confirm": message.confirm.model_dump()}
                    if message.confirm is not None
                    else {}
                ),
                **({"via": message.via} if message.via else {}),
            },
        )
        return message.model_copy(update={"seq": recorded.seq})

    def _launch(
        self,
        meeting_id: str,
        kind: str,
        symbols: list[str],
        trigger: str,
        *,
        is_resume: bool,
    ) -> None:
        ctx = self._context(meeting_id, kind, trigger)
        self._contexts[meeting_id] = ctx
        self._tasks[meeting_id] = asyncio.create_task(
            self._run(ctx, symbols, is_resume=is_resume), name=f"meeting-{meeting_id}"
        )

    async def _run(
        self, ctx: MeetingContext, symbols: list[str], *, is_resume: bool
    ) -> None:
        config = {"configurable": {"thread_id": ctx.meeting_id}}
        timed_out = False
        await load_briefing(ctx)
        await meeting_card(ctx)
        await warm_prompts(ctx)
        async with AsyncSqliteSaver.from_conn_string(
            str(self._checkpoint_path)
        ) as saver:
            graph = build_meeting_graph(ctx).compile(checkpointer=saver)
            try:
                # Old design 5.7: a meeting past its time limit holds the rest.
                async with asyncio.timeout(ctx.kind_config.meeting_timeout_s):
                    await graph.ainvoke(
                        None if is_resume else initial_state(ctx.meeting_id, symbols),
                        config,  # type: ignore[arg-type]
                    )
            except TimeoutError:
                timed_out = True
                await self._events.append(
                    ctx.meeting_id,
                    SYSTEM,
                    EventType.ERROR,
                    {"message": "meeting timed out; remaining symbols hold"},
                )
            except Exception as error:
                logger.exception("meeting %s failed", ctx.meeting_id)
                await self._events.append(
                    ctx.meeting_id,
                    SYSTEM,
                    EventType.ERROR,
                    {"message": f"meeting failed and was abandoned: {error}"},
                )
                await self._store.set_meeting_status(
                    ctx.meeting_id, MeetingStatus.ABANDONED, self._clock.now()
                )
                await self._announce(ctx.meeting_id, "failed")
                return
        await self._finish_leftover_messages(ctx)
        await self._store.set_meeting_status(
            ctx.meeting_id, MeetingStatus.FINISHED, self._clock.now()
        )
        await self._announce(ctx.meeting_id, "timeout" if timed_out else "finished")

    async def _announce(self, meeting_id: str, outcome: str) -> None:
        """Tell the finished-meeting hook; a failing hook never affects the
        meeting."""
        if self._on_finished is None:
            return
        try:
            await self._on_finished(meeting_id, outcome)
        except Exception:
            logger.exception("finished-meeting hook failed for %s", meeting_id)

    async def _finish_leftover_messages(self, ctx: MeetingContext) -> None:
        """Messages that arrived after the last checkpoint still get handled."""
        for message in ctx.inbox.drain():
            recorded = (
                await self._store.get_event(ctx.meeting_id, message.seq)
                if message.seq is not None
                else None
            )
            await apply_message_to_finished_meeting(ctx, message.text, recorded)

    async def wait(self, meeting_id: str) -> None:
        await self._tasks[meeting_id]

    def running_ids(self) -> list[str]:
        """Meetings whose task is still going in this process."""
        return [m for m, task in self._tasks.items() if not task.done()]

    def is_running(self, meeting_id: str) -> bool:
        task = self._tasks.get(meeting_id)
        return task is not None and not task.done()

    async def post_message(
        self, meeting_id: str, text: str, via: str | None = None
    ) -> int | None:
        """Send the user's message to a meeting; KeyError if there is none.

        Returns the message's event number, which its answers point back to."""
        record = await self._store.get_meeting(meeting_id)
        if record is None:
            raise KeyError(meeting_id)
        message = await self._record(
            meeting_id, UserMessage.parse(text).model_copy(update={"via": via})
        )
        if self.is_running(meeting_id):
            self._contexts[meeting_id].inbox.put(message)
            return message.seq
        ctx = self._contexts.get(meeting_id) or self._context(meeting_id, record.kind)
        recorded = await self._store.get_event(meeting_id, message.seq or 0)
        await apply_message_to_finished_meeting(ctx, text, recorded)
        return message.seq

    async def post_confirmation(
        self, meeting_id: str, source_seq: int, *, accept: bool
    ) -> bool:
        """Pass the user's Confirm or Dismiss to a running meeting.

        False when the meeting is not running: a waiting change lapsed with it.
        """
        if not self.is_running(meeting_id):
            return False
        message = await self._record(
            meeting_id,
            UserMessage(
                text="Confirm the change" if accept else "Dismiss the change",
                confirm=ChangeConfirmation(source_seq=source_seq, accept=accept),
            ),
        )
        self._contexts[meeting_id].inbox.put(message)
        return True

    async def resume_unfinished(self) -> list[str]:
        """Restart meetings left running by a crash; abandon stale ones."""
        resumed: list[str] = []
        now = self._clock.now()
        for record in await self._store.list_meetings(
            limit=100, status=MeetingStatus.RUNNING
        ):
            if (
                record.meeting_id in self._tasks
                or record.kind not in self._meetings.meetings
            ):
                continue
            limit_s = self._meetings.meetings[record.kind].meeting_timeout_s
            if (now - record.started_at).total_seconds() > limit_s:
                await self._events.append(
                    record.meeting_id,
                    SYSTEM,
                    EventType.ERROR,
                    {"message": "meeting abandoned: it was interrupted too long ago"},
                )
                await self._store.set_meeting_status(
                    record.meeting_id, MeetingStatus.ABANDONED, now
                )
                await self._announce(record.meeting_id, "interrupted")
                continue
            self._launch(
                record.meeting_id,
                record.kind,
                list(record.symbols),
                record.trigger,
                is_resume=True,
            )
            await self._requeue_unanswered(record.meeting_id)
            resumed.append(record.meeting_id)
        return resumed

    async def _requeue_unanswered(self, meeting_id: str) -> None:
        """Put user messages that got no reply before a crash back in the inbox.

        Every handled message leaves at least one event pointing at it.
        """
        events = await self._store.events(meeting_id)
        answered = {e.parent_seq for e in events if e.parent_seq is not None}
        inbox = self._contexts[meeting_id].inbox
        for event in events:
            if event.type is EventType.USER_MESSAGE and event.seq not in answered:
                inbox.put(
                    UserMessage(
                        text=event.content["text"],
                        mention=event.content.get("mention"),
                        seq=event.seq,
                        confirm=event.content.get("confirm"),
                    )
                )

    async def ask_manager(self, question: str) -> str:
        """Answer a question outside any meeting, read-only."""
        # Usage of answers outside meetings is booked under this pseudo meeting.
        ctx = self._context(MANAGER_QA, next(iter(self._meetings.meetings)))
        try:
            account = await self._readonly.get_account()
            facts = (
                f"Cash {account.cash_usd} USD, equity {account.equity_usd} USD, "
                f"positions: "
                + (
                    ", ".join(f"{p.symbol} {p.qty}" for p in account.positions)
                    or "none"
                )
            )
        except BrokerGatewayError as error:
            facts = f"Account data unavailable: {error}"
        manager = self._roles.get(MANAGER)
        request = LlmRequest(
            role_id=MANAGER,
            model=manager.model or "",
            system=await role_system_prompt(ctx, MANAGER),
            messages=[
                facts,
                "No meeting is running. Answer from these facts only; you cannot "
                "change anything or start a trade.",
                f"User question: {question}",
            ],
        )
        recovered = await ask_text(ctx, MANAGER, request)
        if recovered.value is None:
            assert recovered.error is not None
            raise recovered.error
        return recovered.value

    async def quiet_check(self, material: list[str]) -> QuietVerdict:
        """Ask the manager whether a quiet morning still needs the full
        pre-market meeting. Raises on any failure; the
        scheduler then runs the full meeting."""
        ctx = self._context(QUIET_CHECK, "premarket")
        manager = self._roles.get(MANAGER)
        request = LlmRequest(
            role_id=MANAGER,
            model=manager.model or "",
            system=await role_system_prompt(ctx, MANAGER),
            messages=[
                *material,
                time_context(ctx.clock, ctx.calendar),
                QUIET_INSTRUCTION,
            ],
        )
        recovered, _ = await ask_structured(
            ctx, MANAGER, request, QuietVerdict, retry=False
        )
        if recovered.value is None:
            assert recovered.error is not None
            raise recovered.error
        return recovered.value

    async def news_check(self, material: list[str]) -> NewsCheckVerdict:
        """Ask the manager whether a high-scoring news item needs a meeting now.
        Raises on any failure; the waker then starts no
        meeting."""
        ctx = self._context(NEWS_CHECK, next(iter(self._meetings.meetings)))
        manager = self._roles.get(MANAGER)
        request = LlmRequest(
            role_id=MANAGER,
            model=manager.model or "",
            system=await role_system_prompt(ctx, MANAGER),
            messages=[
                *material,
                time_context(ctx.clock, ctx.calendar),
                NEWS_CHECK_INSTRUCTION,
            ],
        )
        recovered, _ = await ask_structured(
            ctx, MANAGER, request, NewsCheckVerdict, retry=False
        )
        if recovered.value is None:
            assert recovered.error is not None
            raise recovered.error
        return recovered.value

    def paused_providers(self, kind: str) -> list[str]:
        """Paused providers that serve a core role sitting in a stage of
        ``kind``; a scheduled meeting of that kind waits for them."""
        if self._breakers is None:
            return []
        paused = self._breakers.paused()
        if not paused:
            return []
        core = set(self._meetings.attendance.core)
        seated = {
            role_id
            for stage in self._meetings.meetings[kind].stages
            for role_id in stage.roles
            if role_id in core
        }
        needed: set[str] = set()
        for role_id in seated:
            model = self._roles.get(role_id).model
            price = self._pricing.models.get(model or "")
            if price is not None:
                needed.add(price.provider)
        return sorted(needed & paused)

    async def close(self) -> None:
        for task in self._tasks.values():
            if not task.done():
                task.cancel()
        for task in self._tasks.values():
            # Shutting down: a task's own failure was already recorded.
            with contextlib.suppress(BaseException):
                await task
