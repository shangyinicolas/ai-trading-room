import math
from datetime import UTC, date, datetime, timedelta

import httpx

from core.calendar import TradingCalendar
from core.clock import FixedClock
from mcp_servers.data.breadth_source import BreadthScore, BreadthSource
from mcp_servers.data.models import Unavailable

DETAIL = "https://example.test/detail.csv"
SUMMARY = "https://example.test/summary.csv"
HEADER = (
    "Date,S&P500_Price,Breadth_Index_Raw,Breadth_Index_200MA,Breadth_Index_8MA,"
    "Breadth_200MA_Trend,Bearish_Signal,Is_Peak,Is_Trough,Is_Trough_8MA_Below_04"
)


def detail_csv(last_day: date, days: int = 400) -> str:
    lines = [HEADER]
    for i in range(days):
        day = last_day - timedelta(days=days - 1 - i)
        level = 0.55 + 0.1 * math.sin(i / 20)
        lines.append(
            f"{day.isoformat()},{5000 + i},{level:.3f},0.55,{level:.3f},1,False,"
            f"{'True' if i % 90 == 45 else 'False'},"
            f"{'True' if i % 90 == 0 else 'False'},False"
        )
    return "\n".join(lines) + "\n"


SUMMARY_CSV = (
    "Metric,Value\nAverage Peaks (200MA),0.73\nAverage Troughs (8MA < 0.4),0.33\n"
)


def _source(
    detail: str, *, now: datetime, fail: bool = False
) -> tuple[BreadthSource, list[str]]:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        if fail:
            return httpx.Response(503)
        body = detail if str(request.url) == DETAIL else SUMMARY_CSV
        return httpx.Response(200, text=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    source = BreadthSource(
        client,
        detail_url=DETAIL,
        summary_url=SUMMARY,
        calendar=TradingCalendar(),
        clock=FixedClock(now),
    )
    return source, requested


NOW = datetime(2026, 11, 18, 14, 0, tzinfo=UTC)


async def test_fresh_data_gives_score_and_zone() -> None:
    source, _ = _source(detail_csv(date(2026, 11, 17)), now=NOW)
    score = await source.latest()
    assert isinstance(score, BreadthScore)
    assert 0 <= score.score <= 100
    assert score.zone in {"Strong", "Healthy", "Neutral", "Weakening", "Critical"}
    assert score.data_date == date(2026, 11, 17)
    assert score.source == "tradermonty"


async def test_stale_data_is_unavailable() -> None:
    source, _ = _source(detail_csv(date(2026, 11, 6)), now=NOW)
    result = await source.latest()
    assert isinstance(result, Unavailable)
    assert "stale" in result.reason


async def test_download_failure_is_unavailable() -> None:
    source, _ = _source(detail_csv(date(2026, 11, 17)), now=NOW, fail=True)
    result = await source.latest()
    assert isinstance(result, Unavailable)


async def test_downloads_once_per_new_york_day() -> None:
    source, requested = _source(detail_csv(date(2026, 11, 17)), now=NOW)
    await source.latest()
    await source.latest()
    assert len(requested) == 2  # detail and summary once each


async def test_missing_columns_is_unavailable() -> None:
    source, _ = _source("Date,Other\n2026-11-17,1\n", now=NOW)
    result = await source.latest()
    assert isinstance(result, Unavailable)
