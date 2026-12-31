"""Run the web meeting room: ``uv run python -m backend [--embedded-fake-broker]``.

Normally the backend talks to the separately running broker gateway over MCP.
With ``--embedded-fake-broker`` it starts the fake
broker in-process instead, for demos and development.
"""

import argparse
import asyncio
import logging
import os
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Literal

import httpx
import uvicorn
from mcp.client import Client

from backend.app import create_app, server_config
from backend.coach_chat import coach_request, decide_proposal
from backend.config_admin.live import LiveConfig
from backend.news_control import NewsControl
from backend.scheduler_control import SchedulerControl
from backend.services import AppServices
from backend.settings import BackendSettings
from backend.watchlist import ListService
from core.bind import bind_host
from core.calendar import TradingCalendar
from core.clock import Clock, SystemClock
from core.paths import CODE_ROOT, project_root
from core.secrets import Secrets, load_secrets, trading_token
from core.settings import (
    BrokerSettings,
    ConfigMissingError,
    RiskSettings,
    UniverseSettings,
    load_settings,
)
from mcp_servers.broker.account_guard import claim_database
from mcp_servers.broker.fake import FakeAdapter
from mcp_servers.broker.server import build_readonly_server, build_trading_server
from mcp_servers.broker.service import BrokerService
from mcp_servers.broker.store import TradingStore
from mcp_servers.data.launch import open_data_clients
from mcp_servers.data.yfinance_source import YFinanceSource
from meeting.breaker import ProviderBreakers
from meeting.broker_gateway import McpBrokerGateway
from meeting.broker_gateway import trading_client as trading_client_for
from meeting.conclusion_push import ConclusionPusher
from meeting.config import MeetingConfig, RolesConfig, validate_meeting_safety
from meeting.costs import PricingConfig
from meeting.demo_llm import DemoLlm
from meeting.events import EventLog
from meeting.fake_llm import holding_fake_llm
from meeting.graph import quote_ready_check, release_queued_orders
from meeting.llm import LlmClient
from meeting.recovery import available_providers
from meeting.recovery_alerts import RecoveryAlerts
from meeting.routing_llm import PROVIDER_KEYS, RoutingLlm, provider_key
from meeting.runner import MeetingRunner
from meeting.store import MeetingStore
from meeting.telegram_inbox import TelegramListener
from meeting.toolbox import Toolbox
from newswatch.assemble import StoreWatch, assemble
from newswatch.briefing import Briefing
from newswatch.context import NewsTriggerContext
from newswatch.service import NewsWatch
from newswatch.settings import NewsWatchSettings
from newswatch.store import NewsStore
from notify.models import Notice, NoticeKind
from notify.notifier import notifier_from_secrets
from notify.settings import NotifyPrefs, NotifySettings
from notify.telegram_api import TelegramApi
from reflection.coach import Reflector
from reflection.push import ReflectionPusher
from scheduler.market import McpMarketData, McpReference, NoMarketData
from scheduler.schedule import next_premarket_at
from scheduler.service import Scheduler
from scheduler.settings import SchedulerSettings
from strategylab.service import StrategyLabService
from trackrecord.service import TrackRecordService, absolute_symbols_for

PROJECT_ROOT = project_root()
logger = logging.getLogger("backend")


@dataclass(frozen=True)
class BackendConfig:
    backend: BackendSettings
    risk: RiskSettings
    universe: UniverseSettings
    broker: BrokerSettings
    roles: RolesConfig
    meetings: MeetingConfig
    pricing: PricingConfig
    config_dir: Path
    scheduler: SchedulerSettings | None = None
    """None when config/local/scheduler.yaml is missing: nothing is scheduled."""
    newswatch: NewsWatchSettings | None = None
    """None when config/local/newswatch.yaml is missing: no news monitor."""
    notify: NotifySettings = field(default_factory=NotifySettings)
    """Push settings; the defaults when config/local/notify.yaml is missing."""

    def with_data_dir(self, data_dir: Path) -> "BackendConfig":
        return replace(
            self, backend=self.backend.model_copy(update={"data_dir": data_dir})
        )

    def data_path(self, name: str) -> Path:
        base = self.backend.data_dir
        return (base if base.is_absolute() else PROJECT_ROOT / base) / name


def _optional_scheduler(config_dir: Path) -> SchedulerSettings | None:
    try:
        return load_settings(SchedulerSettings, "scheduler", config_dir)
    except ConfigMissingError:
        return None


def _optional_newswatch(config_dir: Path) -> NewsWatchSettings | None:
    try:
        return load_settings(NewsWatchSettings, "newswatch", config_dir)
    except ConfigMissingError:
        return None


def _optional_notify(config_dir: Path) -> NotifySettings:
    try:
        return load_settings(NotifySettings, "notify", config_dir)
    except ConfigMissingError:
        return NotifySettings()


DEMO_DELAY_S = 1.2
"""Pause before each demo answer, so the meeting can be followed."""


def choose_llm(
    choice: Literal["fake", "anthropic", "real"],
    pricing: PricingConfig,
    secrets: Secrets,
    breakers: ProviderBreakers | None = None,
    *,
    embedded_fake_broker: bool = False,
) -> LlmClient:
    """The fake LLM, or every provider routed by pricing.yaml; "anthropic" is
    the older name for "real". No key is needed until a role speaks.

    Only the embedded fake broker gets the demo script, whose trader buys; with
    any other broker the fake LLM always holds."""
    if choice == "fake":
        if embedded_fake_broker:
            return DemoLlm(delay_s=DEMO_DELAY_S)
        return holding_fake_llm()
    return RoutingLlm(pricing, secrets, breakers=breakers)


def missing_keys(
    roles: RolesConfig, pricing: PricingConfig, secrets: Secrets
) -> list[str]:
    """One line per LLM role whose model's provider has no key in .env."""
    notes: list[str] = []
    for role in roles.roles:
        if role.model is None or role.model not in pricing.models:
            continue
        provider = pricing.models[role.model].provider
        if provider_key(secrets, provider) is None:
            notes.append(
                f"{role.id} uses {role.model}: set {PROVIDER_KEYS[provider]} in .env"
            )
    return notes


def fallback_notes(
    chain: list[str], pricing: PricingConfig, secrets: Secrets
) -> list[str]:
    """One line saying which backup models can be used and which cannot."""
    have = available_providers(secrets)
    usable: list[str] = []
    notes: list[str] = []
    for name in chain:
        price = pricing.models.get(name)
        if price is None:
            notes.append(f"backup {name} has no price in pricing.yaml; skipped")
        elif price.provider not in have:
            notes.append(
                f"backup {name}: set {PROVIDER_KEYS[price.provider]} in .env; skipped"
            )
        else:
            usable.append(name)
    if chain:
        notes.append(f"backup models in use, in order: {', '.join(usable) or 'none'}")
    return notes


def keys_from_environment(env_file: Path) -> list[str]:
    """Provider keys set in the machine's environment; those win over .env and
    may be a work key, so the backend warns about each one."""
    in_file = {
        line.split("=", 1)[0].strip()
        for line in (
            env_file.read_text(encoding="utf-8").splitlines()
            if env_file.is_file()
            else []
        )
        if "=" in line and not line.lstrip().startswith("#")
    }
    return [
        name
        for name in PROVIDER_KEYS.values()
        if os.environ.get(name) and name not in in_file
    ]


def load_backend_config(config_dir: Path) -> BackendConfig:
    """Personal configs from ``config_dir/local``; refuses unsafe meetings."""
    config = BackendConfig(
        backend=load_settings(BackendSettings, "backend", config_dir),
        risk=load_settings(RiskSettings, "risk", config_dir),
        universe=load_settings(UniverseSettings, "universe", config_dir),
        broker=load_settings(BrokerSettings, "broker", config_dir),
        roles=load_settings(RolesConfig, "roles", config_dir),
        meetings=load_settings(MeetingConfig, "meeting", config_dir),
        pricing=load_settings(PricingConfig, "pricing", config_dir),
        config_dir=config_dir,
        scheduler=_optional_scheduler(config_dir),
        newswatch=_optional_newswatch(config_dir),
        notify=_optional_notify(config_dir),
    )
    validate_meeting_safety(config.meetings, config.roles)
    dispatch = config.meetings.attendance.dispatch_model
    if dispatch is not None and dispatch not in config.pricing.models:
        raise ValueError(
            f"meeting.yaml attendance.dispatch_model {dispatch} has no price in "
            "pricing.yaml"
        )
    return config


async def _embedded_broker(
    config: BackendConfig, stack: AsyncExitStack
) -> tuple[Client, Client]:
    if config.broker.fake is None:
        raise ValueError("the embedded fake broker needs a fake section in broker.yaml")
    clock = SystemClock()
    store = await TradingStore.open(config.data_path("trading.db"))
    stack.push_async_callback(store.close)
    # Never let demo orders into the database of a real account.
    await claim_database(store, "fake")
    service = BrokerService(
        adapter=FakeAdapter(config.broker.fake, clock),
        store=store,
        calendar=TradingCalendar(),
        clock=clock,
        universe=config.universe,
        risk=config.risk,
        broker=config.broker,
        stop_file=config.data_path("STOP"),
    )
    readonly = await stack.enter_async_context(Client(build_readonly_server(service)))
    trading = await stack.enter_async_context(Client(build_trading_server(service)))
    return readonly, trading


async def build_services(
    config: BackendConfig,
    secrets: Secrets,
    stack: AsyncExitStack,
    *,
    embedded_fake_broker: bool,
) -> AppServices:
    """Open stores and broker connections; ``stack`` closes them on exit."""
    if embedded_fake_broker:
        readonly_client, trading_client = await _embedded_broker(config, stack)
    else:
        readonly_client = await stack.enter_async_context(
            Client(config.backend.broker_readonly_url)
        )
        trading_client = await stack.enter_async_context(
            trading_client_for(
                config.backend.broker_trading_url, trading_token(secrets)
            )
        )
    data_clients = await open_data_clients(
        stack,
        config.config_dir,
        in_process=embedded_fake_broker,
        broker_readonly=readonly_client,
    )
    clock = SystemClock()
    store = await MeetingStore.open(config.data_path("meetings.db"))
    stack.push_async_callback(store.close)
    events = EventLog(store, clock)
    news_store: NewsStore | None = None
    briefing: Briefing | None = None
    if config.newswatch is not None and config.newswatch.enabled:
        news_store = await NewsStore.open(config.data_path("meetings.db"))
        stack.push_async_callback(news_store.close)
        briefing = Briefing(
            news_store,
            config.newswatch.briefing,
            clock,
            same_story_similarity=config.newswatch.waker.same_story_similarity,
        )
    for name in keys_from_environment(PROJECT_ROOT / ".env"):
        logger.warning(
            "%s comes from the system environment, not .env: make sure it is "
            "your personal key",
            name,
        )
    for note in (
        missing_keys(config.roles, config.pricing, secrets)
        if config.backend.llm != "fake"
        else []
    ):
        logger.warning("%s; that role will be absent", note)
    if config.backend.llm != "fake":
        for note in fallback_notes(
            config.meetings.recovery.fallback_models, config.pricing, secrets
        ):
            logger.info("%s", note)
    breakers = _provider_breakers(config.meetings, clock, secrets, stack)
    llm: LlmClient = choose_llm(
        config.backend.llm,
        config.pricing,
        secrets,
        breakers,
        embedded_fake_broker=embedded_fake_broker,
    )
    readonly = McpBrokerGateway(readonly_client)
    trading = McpBrokerGateway(trading_client)
    market_client = data_clients.get("market-data")
    market = McpMarketData(market_client) if market_client else NoMarketData()
    prefs = NotifyPrefs(config.notify.telegram)
    late = _Late()
    conclusions = _conclusion_pusher(
        secrets,
        stack,
        store,
        clock,
        prefs,
        late,
        lambda: {r.id: r.display_name for r in config.roles.roles},
    )
    alerts_http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(alerts_http.aclose)
    recovery_alerts = RecoveryAlerts(
        notifier_from_secrets(secrets, alerts_http),
        prefs,
        clock,
        config.meetings.recovery,
    )
    runner = MeetingRunner(
        alerts=recovery_alerts,
        available_providers=lambda: available_providers(secrets),
        on_finished=conclusions.conclude,
        store=store,
        events=events,
        checkpoint_path=config.data_path("checkpoints.db"),
        llm=llm,
        readonly=readonly,
        trading=trading,
        roles=config.roles,
        meetings=config.meetings,
        universe=config.universe,
        risk=config.risk,
        allow_fractional_shares=config.broker.allow_fractional_shares,
        pricing=config.pricing,
        clock=clock,
        project_root=PROJECT_ROOT,
        toolbox=Toolbox(data_clients),
        market=market,
        breakers=breakers,
        trigger_news=NewsTriggerContext(news_store) if news_store else None,
        briefing=briefing,
    )
    stack.push_async_callback(runner.close)
    telegram_api = _start_telegram_replies(
        secrets, stack, store, events, runner, prefs, clock, config, late
    )
    failed = await store.fail_running_reflections("backend restarted", clock.now())
    if failed:
        logger.warning("%s reflection(s) stopped by the restart marked failed", failed)
    reflector = Reflector(
        store=store,
        coach_llm=llm,
        role_llm=llm,
        broker=readonly,
        pricing=config.pricing,
        clock=clock,
        project_root=PROJECT_ROOT,
        roles=config.roles,
        meetings=config.meetings,
        risk=config.risk,
        on_done=ReflectionPusher(
            store=store,
            notifier=notifier_from_secrets(secrets, alerts_http),
            api=telegram_api,
            prefs=prefs,
            roles=lambda: (
                late.services.roles if late.services is not None else config.roles
            ),
            project_root=PROJECT_ROOT,
        ).done,
    )
    stack.push_async_callback(reflector.close)
    resumed = await runner.resume_unfinished()
    if resumed:
        logger.info("resumed meetings: %s", ", ".join(resumed))
    scheduler = SchedulerControl(
        _scheduler_factory(
            config,
            stack,
            runner,
            store,
            events,
            readonly,
            trading,
            data_clients,
            clock,
            secrets,
            reflector,
            briefing,
        )
    )
    stack.push_async_callback(scheduler.close)
    await scheduler.apply(config.scheduler)
    if not scheduler.running:
        logger.info("scheduler off: meetings start only by hand")
    lists = ListService(
        store=store,
        universe=config.universe,
        market=market,
        readonly=readonly,
        clock=clock,
        scheduler_on=scheduler.running,
    )
    await lists.seed_if_missing()
    services = AppServices(
        lists=lists,
        store=store,
        events=events,
        runner=runner,
        roles=config.roles,
        meetings=config.meetings,
        readonly=readonly,
        allow_manual_meetings=config.backend.allow_manual_meetings,
        scheduler=scheduler,
        config_dir=config.config_dir,
        project_root=PROJECT_ROOT,
    )
    late.services = services
    services.notify_prefs = prefs
    services.reflector = reflector
    services.breakers = breakers
    services.recovery_alerts = recovery_alerts
    services.budget = config.scheduler
    services.pricing = config.pricing
    services.universe = config.universe
    if isinstance(llm, RoutingLlm):
        services.llm_router = llm
    services.live = LiveConfig(config.config_dir, runner, scheduler, services)
    if news_store is not None and config.newswatch is not None:
        await _start_newswatch(
            config,
            secrets,
            stack,
            services,
            news_store,
            llm,
            data_clients,
            briefing,
        )
    return services


class _Late:
    """The app services, set once they exist: the finished-meeting push is built
    before them but reads the scheduler and the news monitor when it fires."""

    services: AppServices | None = None


def _start_telegram_replies(
    secrets: Secrets,
    stack: AsyncExitStack,
    store: MeetingStore,
    events: EventLog,
    runner: MeetingRunner,
    prefs: NotifyPrefs,
    clock: Clock,
    config: BackendConfig,
    late: _Late,
) -> TelegramApi | None:
    """Listen for the owner's Telegram replies (Telegram reply design 6).

    Always started when a bot is configured; the loop idles until
    ``notify.telegram.inbound.enabled`` is turned on, so the setting needs no
    restart."""
    token = secrets.telegram_bot_token
    chat_id = secrets.telegram_chat_id
    if token is None or not chat_id:
        logger.info("telegram replies: no bot configured; not listening")
        return None
    http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(http.aclose)
    api = TelegramApi(token, chat_id, http)

    async def coach(text: str) -> tuple[str, str] | None:
        if late.services is None:
            return None
        outcome = await coach_request(late.services, text)
        return None if outcome is None else (outcome.key, outcome.reason)

    async def decide(proposal_id: int, accepting: bool) -> str:
        if late.services is None:
            return "not_applied"
        return await decide_proposal(late.services, proposal_id, accepting)

    listener = TelegramListener(
        api=api,
        coach=coach,
        decide=decide,
        runner=runner,
        store=store,
        events=events,
        settings=lambda: prefs.telegram.inbound,
        prefs=prefs,
        clock=clock,
        role_names=lambda: {r.id: r.display_name for r in config.roles.roles},
        owner_chat_id=chat_id,
    )
    task = asyncio.create_task(listener.run())

    async def stop() -> None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await listener.close()

    stack.push_async_callback(stop)
    return api


def _conclusion_pusher(
    secrets: Secrets,
    stack: AsyncExitStack,
    store: MeetingStore,
    clock: Clock,
    prefs: NotifyPrefs,
    late: _Late,
    role_names: Callable[[], Mapping[str, str]],
) -> ConclusionPusher:
    http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(http.aclose)

    def scheduler_running() -> bool:
        services = late.services
        return (
            services is not None
            and services.scheduler is not None
            and services.scheduler.running
        )

    async def next_meeting(now: datetime) -> datetime | None:
        services = late.services
        if not scheduler_running() or services is None or services.budget is None:
            return None
        return next_premarket_at(now, TradingCalendar(), services.budget)

    def next_release(now: datetime) -> tuple[str, datetime] | None:
        monitor = late.services.newswatch if late.services is not None else None
        event = monitor.next_release(now) if monitor is not None else None
        return None if event is None else (event.title, event.starts_at)

    return ConclusionPusher(
        store=store,
        notifier=notifier_from_secrets(secrets, http),
        prefs=prefs,
        clock=clock,
        next_meeting=next_meeting,
        next_release=next_release,
        scheduler_running=scheduler_running,
        role_names=role_names,
    )


async def _start_newswatch(
    config: BackendConfig,
    secrets: Secrets,
    stack: AsyncExitStack,
    services: AppServices,
    news_store: NewsStore,
    llm: LlmClient,
    data_clients: dict[str, Client],
    briefing: Briefing | None,
) -> None:
    """Start the news monitor beside the scheduler."""
    settings = config.newswatch
    assert settings is not None
    http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(http.aclose)

    async def held() -> frozenset[str]:
        account = await services.readonly.get_account()
        # News about the market moves the core ETF only through its own review.
        return frozenset(
            p.symbol for p in account.positions if not config.universe.is_core(p.symbol)
        )

    runner = services.runner
    notifier = notifier_from_secrets(secrets, http)
    dates = McpReference(
        news=data_clients.get("news"),
        fundamentals=data_clients.get("fundamentals"),
    )

    def make(current: NewsWatchSettings) -> NewsWatch:
        """Also what a settings or price change rebuilds the monitor with."""
        pricing = services.pricing or config.pricing
        built = assemble(
            settings=current,
            secrets=secrets,
            client=http,
            clock=SystemClock(),
            news_store=news_store,
            meeting_store=services.store,
            watch=StoreWatch(held, services.store, current),
            # The fake LLM has no triage answers: rules alone rate the items.
            llm=None if config.backend.llm == "fake" else llm,
            pricing=pricing,
            shared_budget=lambda: services.budget,
            notifier=notifier,
            checker=runner,
            starter=runner,
            meeting_kinds=lambda: runner.meeting_kinds,
            dates=dates,
            project_root=PROJECT_ROOT,
            briefing=briefing,
            prefs=services.notify_prefs,
        )
        if briefing is not None:
            briefing.update_config(
                current.briefing, current.waker.same_story_similarity
            )
        return built

    monitor = make(settings)
    control = NewsControl(make, monitor)
    services.news_control = control
    if not set(settings.waker.meeting_kinds) & set(runner.meeting_kinds):
        logger.warning(
            "news monitor: no meeting kind from %s in meeting.yaml; alerts will "
            "not start meetings (copy the news kind from meeting.example.yaml)",
            list(settings.waker.meeting_kinds),
        )
    services.news_store = news_store
    services.newswatch = monitor
    stack.push_async_callback(control.close)
    monitor.start()
    logger.info(
        "news monitor on: %s",
        ", ".join(h.name for h in monitor.health() if h.state != "off") or "no source",
    )


def _provider_breakers(
    meetings: MeetingConfig, clock: Clock, secrets: Secrets, stack: AsyncExitStack
) -> ProviderBreakers:
    """One breaker set for every provider; a pause sends one push notice."""
    http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(http.aclose)
    notifier = notifier_from_secrets(secrets, http)

    async def on_pause(provider: str) -> None:
        config = breakers.config
        await notifier.send(
            Notice(
                kind=NoticeKind.PROVIDER_PAUSED,
                title="LLM provider paused",
                detail=(
                    f"{provider} failed {config.failures} times in a row; paused "
                    f"{config.pause_minutes} minutes. Scheduled meetings wait for it."
                ),
            )
        )

    breakers = ProviderBreakers(meetings.provider_breaker, clock, on_pause)
    return breakers


def _scheduler_factory(
    config: BackendConfig,
    stack: AsyncExitStack,
    runner: MeetingRunner,
    store: MeetingStore,
    events: EventLog,
    readonly: McpBrokerGateway,
    trading: McpBrokerGateway,
    data_clients: dict[str, Client],
    clock: SystemClock,
    secrets: Secrets,
    reflector: Reflector,
    briefing: Briefing | None = None,
) -> Callable[[SchedulerSettings], Scheduler]:
    """Builds the scheduler loop each time the scheduler is switched on."""
    http = httpx.AsyncClient(timeout=10)
    stack.push_async_callback(http.aclose)
    notifier = notifier_from_secrets(secrets, http)

    def build(settings: SchedulerSettings) -> Scheduler:
        missing = {"premarket", "lite"} - set(runner.meeting_kinds)
        if missing:
            raise ValueError(
                f"the scheduler needs meeting kinds {sorted(missing)} in meeting.yaml"
            )
        market_client = data_clients.get("market-data")
        if market_client is None:
            logger.warning(
                "scheduler without market data: the list cannot be generated and "
                "big-move checks are off"
            )
        market = McpMarketData(market_client) if market_client else NoMarketData()

        quote_ready = quote_ready_check(trading, clock, config.risk.quote_max_age_s)

        async def release(meeting_id: str, wait_for_quotes: bool) -> int:
            return len(
                await release_queued_orders(
                    store,
                    events,
                    trading,
                    meeting_id,
                    reprice_max_gap_pct=scheduler.settings.reprice_max_gap_pct,
                    quote_ready=quote_ready if wait_for_quotes else None,
                )
            )

        scheduler = Scheduler(
            settings=settings,
            runner=runner,
            store=store,
            readonly=readonly,
            market=market,
            universe=config.universe,
            calendar=TradingCalendar(),
            clock=clock,
            release_orders=release,
            notifier=notifier,
            reflector=reflector,
            quiet=runner,
            briefing=briefing,
            track_record=TrackRecordService(
                store,
                YFinanceSource(clock=clock),
                calendar=TradingCalendar(),
                clock=clock,
                absolute_symbols=absolute_symbols_for(config.universe),
            ),
            strategy_lab=StrategyLabService(
                store,
                YFinanceSource(clock=clock),
                # The loop's pool and settings change on reload; read them per run.
                pool=lambda: scheduler.universe.list_pool(),
                settings=lambda: scheduler.settings.strategy_lab,
                calendar=TradingCalendar(),
                clock=clock,
            ),
            reference=McpReference(
                news=data_clients.get("news"),
                fundamentals=data_clients.get("fundamentals"),
            ),
        )
        return scheduler

    return build


async def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m backend")
    parser.add_argument("--embedded-fake-broker", action="store_true")
    args = parser.parse_args(argv)
    config = load_backend_config(PROJECT_ROOT / "config")
    secrets = load_secrets(PROJECT_ROOT / ".env")
    async with AsyncExitStack() as stack:
        services = await build_services(
            config, secrets, stack, embedded_fake_broker=args.embedded_fake_broker
        )
        dist = CODE_ROOT / "web" / "dist"
        app = create_app(
            services,
            secrets,
            web_dist=dist if dist.is_dir() else None,
            allowed_hosts=config.backend.allowed_hosts,
        )
        host = bind_host(config.backend.host)
        logger.info(
            "meeting room on http://%s:%d (llm: %s, broker: %s)",
            host,
            config.backend.port,
            config.backend.llm,
            "embedded fake" if args.embedded_fake_broker else "gateway",
        )
        server = uvicorn.Server(server_config(app, host, config.backend.port))
        await server.serve()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    asyncio.run(main())
