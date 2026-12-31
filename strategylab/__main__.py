"""Refresh the strategy library once from the command line (no backend needed)."""

import argparse
import asyncio
import sys
from pathlib import Path

from core.calendar import TradingCalendar
from core.clock import SystemClock
from core.settings import ConfigMissingError, UniverseSettings, load_settings
from mcp_servers.data.yfinance_source import YFinanceSource
from meeting.store import MeetingStore
from scheduler.settings import SchedulerSettings, StrategyLabSettings
from strategylab.models import StrategyLabSnapshot
from strategylab.service import StrategyLabService


def _lab_settings(config_dir: Path) -> StrategyLabSettings:
    try:
        return load_settings(SchedulerSettings, "scheduler", config_dir).strategy_lab
    except ConfigMissingError:
        return StrategyLabSettings()


async def run(data_dir: Path, config_dir: Path = Path("config")) -> int:
    universe = load_settings(UniverseSettings, "universe", config_dir)
    settings = _lab_settings(config_dir)
    clock = SystemClock()
    store = await MeetingStore.open(data_dir / "meetings.db")
    try:
        service = StrategyLabService(
            store,
            YFinanceSource(clock=clock),
            pool=universe.list_pool,
            settings=lambda: settings,
            calendar=TradingCalendar(),
            clock=clock,
        )
        snapshot = await service.refresh()
    finally:
        await store.close()
    if snapshot is None:
        print("no snapshot written (SPY prices unavailable)")
        return 1
    for line in strategy_lines(snapshot):
        print(line)
    print(f"snapshot at {snapshot.computed_at.isoformat()}")
    return 0


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:+.1f}%"


def strategy_lines(snapshot: StrategyLabSnapshot) -> list[str]:
    lines = []
    for record in snapshot.strategies:
        window = record.live if record.ranked_on == "live" else record.backtest
        hit = "-" if window.hit_rate is None else f"{window.hit_rate:.2f}"
        lines.append(
            f"{record.rank:>2} {record.info.id} {record.status} {record.ranked_on} "
            f"{_pct(window.total_return)} pool {_pct(window.pool_return)} "
            f"dd {_pct(window.max_drawdown)} hit {hit} ({window.matured})"
        )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m strategylab")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.data_dir, args.config_dir)))


if __name__ == "__main__":
    main()
