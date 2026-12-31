"""Run the no-cost simulation: ``uv run python -m sim --days 20``.

Uses real daily bars from yfinance (downloaded once into data/sim/) unless
``--synthetic`` is given. No LLM API is called; the report is written to
data/sim/report-<time>.md.
"""

import argparse
import asyncio
import logging
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from core.clock import NEW_YORK
from core.settings import UniverseSettings, load_example_settings, load_settings
from sim.history import History, download_history, synthetic_history
from sim.runner import CONFIG_DIR, PROJECT_ROOT, SimConfig, simulate, summary

_WARMUP_DAYS = 90
"""Trading days of history before the first simulated day (50-day averages)."""


def _universe() -> UniverseSettings:
    try:
        return load_settings(UniverseSettings, "universe", CONFIG_DIR)
    except Exception:
        return load_example_settings(UniverseSettings, "universe", CONFIG_DIR)


def _history(args: argparse.Namespace, universe: UniverseSettings) -> History:
    symbols = [*universe.list_pool(), *universe.inverse_etfs]
    total = args.days + _WARMUP_DAYS
    if args.synthetic:
        start = datetime.now(NEW_YORK).date() - timedelta(days=int(total * 1.6))
        return synthetic_history(symbols, start, total, seed=args.seed)
    end = datetime.now(NEW_YORK).date() - timedelta(days=1)
    start = end - timedelta(days=int(total * 1.6))
    cache = PROJECT_ROOT / "data" / "sim" / f"bars-{start}-{end}-{len(symbols)}.json"
    return download_history(symbols, start, end, cache)


async def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m sim")
    parser.add_argument("--days", type=int, default=20)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--chaos", type=float, default=0.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--restart-day", type=int, default=None)
    parser.add_argument("--outage-day", type=int, default=None)
    args = parser.parse_args()
    universe = _universe()
    history = await asyncio.to_thread(_history, args, universe)
    config = SimConfig(
        days=args.days,
        chaos=args.chaos,
        seed=args.seed,
        restart_on_day=args.restart_day,
        gateway_outage_on_day=args.outage_day,
    )
    with tempfile.TemporaryDirectory() as workdir:
        report = await simulate(history, config, Path(workdir), universe=universe)
    out = (
        PROJECT_ROOT
        / "data"
        / "sim"
        / f"report-{datetime.now(NEW_YORK):%Y%m%d-%H%M%S}.md"
    )
    await asyncio.to_thread(out.parent.mkdir, parents=True, exist_ok=True)
    await asyncio.to_thread(out.write_text, report.to_markdown(), encoding="utf-8")
    for line in summary(report):
        print(line)
    for violation in report.violations:
        print(f"VIOLATION: {violation}")
    print(f"report: {out}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main())
