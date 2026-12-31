"""Run one meeting against the in-process fake broker and print its events.

    uv run python -m meeting.demo --llm fake NVDA SPY

With ``--llm real`` (alias ``anthropic``) each role calls its model's provider
with the personal keys from .env; it prints an estimate first and asks for
confirmation (no real LLM run without consent).
"""

import argparse
import asyncio
import sys
import tempfile
from collections.abc import Sequence
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path

from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import SystemClock
from core.secrets import load_secrets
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
from mcp_servers.data.launch import open_data_clients
from meeting.broker_gateway import McpBrokerGateway
from meeting.config import (
    BENCH_STAGES,
    MeetingConfig,
    RolesConfig,
    StageKind,
    validate_meeting_safety,
)
from meeting.costs import PricingConfig
from meeting.events import EventLog
from meeting.fake_llm import holding_fake_llm
from meeting.llm import LlmClient
from meeting.routing_llm import RoutingLlm
from meeting.runner import MeetingRunner
from meeting.store import MeetingStore
from meeting.toolbox import Toolbox

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = PROJECT_ROOT / "config"
# Design 6A.2: about 300k input and 40k output tokens per symbol in a full meeting.
_INPUT_TOKENS_PER_SYMBOL = 300_000
_OUTPUT_TOKENS_PER_SYMBOL = 40_000
# The manager's call-in checkpoint before each bench stage: a short brief in,
# a short structured answer out.
_CHECKPOINTS_PER_SYMBOL = len(BENCH_STAGES)
_CHECKPOINT_INPUT_TOKENS = 4_000
_CHECKPOINT_OUTPUT_TOKENS = 300


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m meeting.demo")
    parser.add_argument("--llm", choices=["fake", "real", "anthropic"], default="fake")
    parser.add_argument("--kind", choices=["premarket", "lite"], default="premarket")
    parser.add_argument(
        "--with-data",
        action="store_true",
        help="give analysts the data MCP servers from config/local/data.yaml",
    )
    parser.add_argument("symbols", nargs="+")
    return parser.parse_args(list(argv))


def _checkpoint_model(
    meetings: MeetingConfig, roles: RolesConfig, kind: str
) -> str | None:
    """The model the manager calls roles in with: dispatch_model, else the chair's."""
    if meetings.attendance.dispatch_model:
        return meetings.attendance.dispatch_model
    chair = "manager"
    for stage in meetings.meetings[kind].stages:
        if stage.kind is StageKind.MANAGER_OPEN:
            chair = stage.roles[0]
            break
    return roles.get(chair).model


def _estimate_usd(
    symbols: int,
    pricing: PricingConfig,
    roles: RolesConfig,
    checkpoint_model: str | None = None,
) -> Decimal:
    """Rough: the tokens of a symbol spread evenly over the LLM roles, each at
    its own model's price (any provider), plus the manager's checkpoints."""
    wanted = {r.model for r in roles.roles if r.model}
    if checkpoint_model:
        wanted.add(checkpoint_model)
    missing = sorted(m for m in wanted if m not in pricing.models)
    if missing:
        raise ValueError(
            f"no price for model {', '.join(missing)}: add it to pricing.yaml"
        )
    checkpoints = Decimal(0)
    if checkpoint_model:
        price = pricing.models[checkpoint_model]
        checkpoints = (
            _CHECKPOINTS_PER_SYMBOL
            * (
                _CHECKPOINT_INPUT_TOKENS * price.input_per_mtok_usd
                + _CHECKPOINT_OUTPUT_TOKENS * price.output_per_mtok_usd
            )
            / Decimal(1_000_000)
        )
    prices = [pricing.models[r.model] for r in roles.roles if r.model is not None]
    if not prices:
        return checkpoints * symbols
    input_prices = sum((p.input_per_mtok_usd for p in prices), Decimal(0))
    output_prices = sum((p.output_per_mtok_usd for p in prices), Decimal(0))
    per_symbol = (
        _INPUT_TOKENS_PER_SYMBOL * input_prices
        + _OUTPUT_TOKENS_PER_SYMBOL * output_prices
    ) / (len(prices) * Decimal(1_000_000))
    return (per_symbol + checkpoints) * symbols


async def run_demo(argv: Sequence[str], data_dir: Path | None = None) -> int:
    args = _parse_args(argv)
    symbols = [symbol.upper() for symbol in args.symbols]
    roles = load_example_settings(RolesConfig, "roles", CONFIG_DIR)
    meetings = load_example_settings(MeetingConfig, "meeting", CONFIG_DIR)
    validate_meeting_safety(meetings, roles)
    pricing = load_example_settings(PricingConfig, "pricing", CONFIG_DIR)
    universe = load_example_settings(UniverseSettings, "universe", CONFIG_DIR)
    risk = load_example_settings(RiskSettings, "risk", CONFIG_DIR)
    broker_settings = load_example_settings(BrokerSettings, "broker", CONFIG_DIR)
    if broker_settings.fake is None:
        raise SystemExit("the example broker config has no fake section")

    llm: LlmClient
    if args.llm in ("real", "anthropic"):
        estimate = _estimate_usd(
            len(symbols),
            pricing,
            roles,
            _checkpoint_model(meetings, roles, args.kind),
        )
        print(f"Real LLM run: about {estimate:.2f} USD (unverified estimate).")
        answer = await asyncio.to_thread(input, "Type yes to continue: ")
        if answer.strip().lower() != "yes":
            print("Cancelled.")
            return 1
        llm = RoutingLlm(pricing, load_secrets(PROJECT_ROOT / ".env"))
    else:
        llm = holding_fake_llm()

    with tempfile.TemporaryDirectory() as scratch:
        root = data_dir or Path(scratch)
        clock = SystemClock()
        trading_store = await TradingStore.open(root / "trading.db")
        meeting_store = await MeetingStore.open(root / "meetings.db")
        broker = BrokerService(
            adapter=FakeAdapter(broker_settings.fake, clock),
            store=trading_store,
            calendar=TradingCalendar(),
            clock=clock,
            universe=universe,
            risk=risk,
            broker=broker_settings,
            stop_file=root / "STOP",
        )
        events = EventLog(meeting_store, clock)
        printer = events.subscribe()

        async def print_events() -> None:
            async for event in printer:
                text = event.content.get("text") or event.content
                print(f"#{event.seq:>3} {event.sender:<22} {event.type:<13} {text}")

        printing = asyncio.create_task(print_events())
        try:
            async with (
                Client(build_readonly_server(broker)) as readonly_client,
                Client(build_trading_server(broker)) as trading_client,
                AsyncExitStack() as data_stack,
            ):
                data_clients = (
                    await open_data_clients(
                        data_stack,
                        CONFIG_DIR,
                        PROJECT_ROOT,
                        in_process=True,
                        broker_readonly=readonly_client,
                    )
                    if args.with_data
                    else {}
                )
                runner = MeetingRunner(
                    store=meeting_store,
                    events=events,
                    checkpoint_path=root / "checkpoints.db",
                    llm=llm,
                    readonly=McpBrokerGateway(readonly_client),
                    trading=McpBrokerGateway(trading_client),
                    roles=roles,
                    meetings=meetings,
                    universe=universe,
                    risk=risk,
                    allow_fractional_shares=broker_settings.allow_fractional_shares,
                    pricing=pricing,
                    clock=clock,
                    project_root=PROJECT_ROOT,
                    toolbox=Toolbox(data_clients),
                )
                meeting_id = await runner.start(args.kind, symbols, trigger="demo")
                await runner.wait(meeting_id)
                usd, _ = await meeting_store.llm_cost_totals(meeting_id)
                await runner.close()
        finally:
            await asyncio.sleep(0)
            printer.close()
            await printing
            await meeting_store.close()
            await trading_store.close()
    print(f"meeting finished; LLM cost {usd:.4f} USD")
    return 0


def main() -> None:
    sys.exit(asyncio.run(run_demo(sys.argv[1:])))


if __name__ == "__main__":
    main()
