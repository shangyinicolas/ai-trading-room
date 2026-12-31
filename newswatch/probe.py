"""Read-only probe: connect the enabled sources, count what arrives, no LLM."""

import asyncio
import contextlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from newswatch.models import NewsItem
from newswatch.sources.base import NewsSource, SourceHealth, supervise


@dataclass(frozen=True)
class ProbeRow:
    name: str
    state: str
    note: str
    items: int
    newest: datetime | None
    median_latency_s: float | None
    last_error: str | None
    headlines: tuple[str, ...] = ()


async def run_probe(
    sources: Sequence[NewsSource],
    off: Sequence[SourceHealth],
    seconds: float,
) -> list[ProbeRow]:
    """Run every source for ``seconds`` seconds and report what each delivered.

    Nothing is stored and no model is called; items only feed the counters.
    """
    seen: dict[str, list[NewsItem]] = {source.name: [] for source in sources}

    def sink_for(name: str):
        async def sink(items: Sequence[NewsItem]) -> None:
            seen[name].extend(items)

        return sink

    tasks = [
        asyncio.create_task(supervise(source, sink_for(source.name)))
        for source in sources
    ]
    try:
        await asyncio.sleep(seconds)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
    rows = [
        ProbeRow(
            name=source.name,
            state=source.health.state,
            note=source.health.note,
            items=len(seen[source.name]),
            newest=max((i.published_at for i in seen[source.name]), default=None),
            median_latency_s=source.health.median_latency_s,
            last_error=source.health.last_error,
            headlines=tuple(
                i.headline
                for i in sorted(
                    seen[source.name], key=lambda i: i.published_at, reverse=True
                )[:3]
            ),
        )
        for source in sources
    ]
    rows += [ProbeRow(h.name, "off", h.note, 0, None, None, None, ()) for h in off]
    return rows


def format_report(rows: Sequence[ProbeRow], *, show_headlines: bool = False) -> str:
    lines: list[str] = []
    for row in rows:
        if row.state == "off":
            lines.append(f"{row.name}: off ({row.note})")
            continue
        newest = row.newest.isoformat(timespec="seconds") if row.newest else "none"
        latency = (
            f"{row.median_latency_s:.1f}s"
            if row.median_latency_s is not None
            else "n/a"
        )
        line = (
            f"{row.name}: {row.state}, items {row.items}, newest {newest}, "
            f"median latency {latency}"
        )
        if row.last_error:
            line += f", last error {row.last_error}"
        lines.append(line)
        if show_headlines:
            lines += [f"    {headline[:100]}" for headline in row.headlines]
    return "\n".join(lines)
