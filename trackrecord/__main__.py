"""Refresh the track record once from the command line (no backend needed)."""

import argparse
import asyncio
import sys
from pathlib import Path

from core.calendar import TradingCalendar
from core.clock import SystemClock
from core.settings import ConfigMissingError, UniverseSettings, load_settings
from mcp_servers.data.yfinance_source import YFinanceSource
from meeting.store import MeetingStore
from trackrecord.models import TrackRecord
from trackrecord.service import TrackRecordService, absolute_symbols_for


def _universe(config_dir: Path) -> UniverseSettings | None:
    try:
        return load_settings(UniverseSettings, "universe", config_dir)
    except ConfigMissingError:
        return None


async def run(data_dir: Path, config_dir: Path = Path("config")) -> int:
    clock = SystemClock()
    store = await MeetingStore.open(data_dir / "meetings.db")
    try:
        service = TrackRecordService(
            store,
            YFinanceSource(clock=clock),
            calendar=TradingCalendar(),
            clock=clock,
            absolute_symbols=absolute_symbols_for(_universe(config_dir)),
        )
        record = await service.refresh()
    finally:
        await store.close()
    if record is None:
        print("no snapshot written (SPY prices unavailable)")
        return 1
    idx = record.horizons.index(5) if 5 in record.horizons else 0
    for role in role_lines(record, idx):
        print(role)
    print(f"snapshot at {record.computed_at.isoformat()}")
    return 0


def role_lines(record: TrackRecord, index: int) -> list[str]:
    lines = []
    for role in record.roles:
        h = role.horizons[index]
        hit = "-" if h.hit_rate is None else f"{h.hit_rate:.2f}"
        ic = "-" if h.ic is None else f"{h.ic:.3f}"
        lines.append(
            f"{role.role_id} {role.kind} {role.calls} "
            f"{h.horizon_days}d {h.matured}/{h.directional}/{hit}/{ic}"
        )
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m trackrecord")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.data_dir, args.config_dir)))


if __name__ == "__main__":
    main()
