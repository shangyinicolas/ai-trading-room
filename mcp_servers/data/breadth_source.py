"""Market breadth score (0 to 100) from tradermonty's public daily CSVs.

The portfolio manager may only use it to be more conservative (decisions
record section 20). Data more than 5 trading days old is refused, not guessed.
"""

import asyncio
import csv
import io
import logging
import math
from datetime import date
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict

from core.calendar import TradingCalendar
from core.clock import Clock
from mcp_servers.data.breadth.bearish_signal_calculator import calculate_bearish_signal
from mcp_servers.data.breadth.cycle_calculator import calculate_cycle_position
from mcp_servers.data.breadth.divergence_calculator import calculate_divergence
from mcp_servers.data.breadth.historical_context_calculator import (
    calculate_historical_percentile,
)
from mcp_servers.data.breadth.ma_crossover_calculator import calculate_ma_crossover
from mcp_servers.data.breadth.scorer import calculate_composite_score
from mcp_servers.data.breadth.trend_level_calculator import (
    calculate_breadth_level_trend,
)
from mcp_servers.data.models import Unavailable

logger = logging.getLogger(__name__)
_SOURCE = "tradermonty"
_REQUIRED = {
    "Date",
    "S&P500_Price",
    "Breadth_Index_Raw",
    "Breadth_Index_200MA",
    "Breadth_Index_8MA",
    "Breadth_200MA_Trend",
    "Bearish_Signal",
    "Is_Peak",
    "Is_Trough",
    "Is_Trough_8MA_Below_04",
}


class BreadthScore(BaseModel):
    model_config = ConfigDict(frozen=True)

    score: float
    zone: str
    data_date: date
    components: dict[str, float]
    source: str = _SOURCE


_FLOATS = (
    "S&P500_Price",
    "Breadth_Index_Raw",
    "Breadth_Index_200MA",
    "Breadth_Index_8MA",
)
_BOOLS = ("Bearish_Signal", "Is_Peak", "Is_Trough", "Is_Trough_8MA_Below_04")


def _bool(text: str) -> bool:
    value = text.strip().lower()
    if value in ("true", "1", "yes"):
        return True
    if value in ("false", "0", "no"):
        return False
    raise ValueError(f"not a boolean: {text!r}")


def _typed(raw: dict[str, str]) -> dict[str, Any]:
    """The typed row the tradermonty calculators expect (same rules as theirs)."""
    row: dict[str, Any] = {"Date": date.fromisoformat(raw["Date"]).isoformat()}
    for column in _FLOATS:
        number = float(raw[column])
        if not math.isfinite(number):
            raise ValueError(f"{column} is not finite")
        row[column] = number
    row["Breadth_200MA_Trend"] = int(raw["Breadth_200MA_Trend"])
    for column in _BOOLS:
        row[column] = _bool(raw[column])
    return row


def _rows(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    names = {(name or "").strip() for name in reader.fieldnames or []}
    if not names >= _REQUIRED:
        raise ValueError("breadth CSV is missing required columns")
    rows: list[dict[str, Any]] = []
    for raw in reader:
        cleaned = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        try:
            rows.append(_typed(cleaned))
        except (ValueError, KeyError) as error:
            logger.debug("skipping a breadth row: %s", error)
    rows.sort(key=lambda row: row["Date"])
    return rows


def _summary(text: str) -> dict[str, str]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    return {
        (row.get("Metric") or "").strip(): (row.get("Value") or "").strip()
        for row in reader
        if row.get("Metric")
    }


def _score(rows: list[dict[str, Any]], summary: dict[str, str]) -> dict[str, Any]:
    """Run the six tradermonty components and their weighted composite."""
    components: dict[str, dict[str, Any]] = {
        "breadth_level_trend": calculate_breadth_level_trend(rows),
        "ma_crossover": calculate_ma_crossover(rows),
        "cycle_position": calculate_cycle_position(rows),
        "bearish_signal": calculate_bearish_signal(rows),
        "historical_percentile": calculate_historical_percentile(rows, summary),
        "divergence": calculate_divergence(rows),
    }
    composite = calculate_composite_score(
        {k: v["score"] for k, v in components.items()},
        {k: v.get("data_available", True) for k, v in components.items()},
    )
    composite["component_scores"] = {
        k: float(v["score"]) for k, v in components.items()
    }
    return composite


class BreadthSource:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        detail_url: str,
        summary_url: str,
        calendar: TradingCalendar,
        clock: Clock,
        max_stale_trading_days: int = 5,
    ) -> None:
        self._max_stale = max_stale_trading_days
        self._client = client
        self._detail_url = detail_url
        self._summary_url = summary_url
        self._calendar = calendar
        self._clock = clock
        self._cached: tuple[date, BreadthScore | Unavailable] | None = None

    async def latest(self) -> BreadthScore | Unavailable:
        """Today's score, downloaded at most once per New York date."""
        today = self._calendar.ny_date(self._clock.now())
        if self._cached is not None and self._cached[0] == today:
            return self._cached[1]
        result = await self._fetch(today)
        self._cached = (today, result)
        return result

    async def _fetch(self, today: date) -> BreadthScore | Unavailable:
        try:
            detail = await self._client.get(self._detail_url)
            summary = await self._client.get(self._summary_url)
            detail.raise_for_status()
            summary.raise_for_status()
            rows = _rows(detail.text)
            if not rows:
                raise ValueError("breadth CSV has no rows")
            data_date = date.fromisoformat(rows[-1]["Date"])
            if self._calendar.trading_days_after(data_date, today) > self._max_stale:
                return Unavailable(
                    reason=f"stale: latest breadth data is from {data_date}",
                    source=_SOURCE,
                )
            composite = await asyncio.to_thread(_score, rows, _summary(summary.text))
        except (httpx.HTTPError, ValueError, KeyError) as error:
            logger.warning("market breadth unavailable: %s", error)
            return Unavailable(reason=f"breadth unavailable: {error}", source=_SOURCE)
        return BreadthScore(
            score=float(composite["composite_score"]),
            zone=str(composite["zone"]),
            data_date=data_date,
            components=composite["component_scores"],
        )
