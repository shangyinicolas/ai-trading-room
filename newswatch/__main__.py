"""``uv run python -m newswatch --probe [--seconds N] [--show]``

Connects the enabled news sources read-only for N seconds and prints, per
source, its state, item count, newest item time and median latency. No model is
called, nothing is stored, and no key or contact string is printed.
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import httpx

from core.clock import SystemClock
from core.secrets import load_secrets
from core.settings import ConfigMissingError, load_example_settings, load_settings
from newswatch.build import build_sources
from newswatch.probe import format_report, run_probe
from newswatch.rules import WatchSets
from newswatch.settings import NewsWatchSettings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _settings(config_dir: Path) -> tuple[NewsWatchSettings, str]:
    try:
        return load_settings(NewsWatchSettings, "newswatch", config_dir), (
            "config/local/newswatch.yaml"
        )
    except ConfigMissingError:
        return (
            load_example_settings(NewsWatchSettings, "newswatch", config_dir),
            "config/newswatch.example.yaml (no personal config yet)",
        )


async def probe(seconds: float, show: bool) -> str:
    settings, origin = _settings(PROJECT_ROOT / "config")
    secrets = load_secrets(PROJECT_ROOT / ".env")
    clock = SystemClock()
    mega = WatchSets(
        benchmarks=frozenset(settings.filter.benchmarks),
        mega_caps=frozenset(settings.filter.mega_caps),
    )

    async def watch() -> WatchSets:
        return mega

    async with httpx.AsyncClient() as client:
        built = build_sources(settings, secrets, client, clock, watch)
        keys = bool(secrets.alpaca_key_id and secrets.alpaca_secret)
        header = [
            f"settings: {origin}",
            f"alpaca keys: {'set' if keys else 'missing'}",
            f"contact for SEC and BLS: {'set' if settings.contact_text else 'not set'}",
            f"probing {len(built.sources)} source(s) for {seconds:.0f} s",
            "no model is called and nothing is stored",
        ]
        rows = await run_probe(built.sources, built.off, seconds)
    return "\n".join([*header, "", format_report(rows, show_headlines=show)])


def print_text(text: str) -> None:
    """Print ``text`` on any console. Headlines carry characters (a pound sign,
    curly quotes) that a legacy Windows code page cannot encode; replace those
    instead of crashing after the whole probe has run."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(text.encode(encoding, errors="replace").decode(encoding))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m newswatch")
    parser.add_argument("--probe", action="store_true", help="read-only source check")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--show", action="store_true", help="also print 3 headlines")
    args = parser.parse_args(argv)
    if not args.probe:
        parser.error(
            "only --probe is supported; the monitor itself runs in the backend"
        )
    logging.basicConfig(level=logging.WARNING)
    report = asyncio.run(probe(max(5.0, args.seconds), args.show))
    print_text(report)


if __name__ == "__main__":
    main()
