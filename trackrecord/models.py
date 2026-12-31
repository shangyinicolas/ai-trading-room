"""A role's call on a symbol, and the raw meeting rows calls are derived from."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict


class CallKind(StrEnum):
    ANALYST = "analyst"
    TRADER = "trader"
    FINAL = "final"


@dataclass(frozen=True)
class Call:
    call_id: str
    meeting_id: str
    role_id: str
    symbol: str
    kind: CallKind
    made_at: datetime
    entry_day: date
    label: str
    signal: Decimal
    detail: dict[str, Any]


@dataclass(frozen=True)
class SourceRow:
    meeting_id: str
    role_id: str
    symbol: str
    at: datetime
    content: dict[str, Any]


class HorizonStats(BaseModel):
    model_config = ConfigDict(frozen=True)

    horizon_days: int
    matured: int
    directional: int
    hits: int
    hit_rate: float | None
    mean_bull_rel: float | None
    mean_bear_rel: float | None
    spread: float | None
    ic: float | None
    enough: bool
    hit_low: float | None = None
    hit_high: float | None = None


class CallOutcome(BaseModel):
    model_config = ConfigDict(frozen=True)

    meeting_id: str
    made_at: datetime
    entry_day: date
    label: str
    signal: float
    returns: list[float | None]
    relative: list[float | None]
    status: list[str] = []


class SymbolRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str
    calls: int
    horizons: list[HorizonStats]
    outcomes: list[CallOutcome]


class RoleRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    role_id: str
    kind: str
    calls: int
    horizons: list[HorizonStats]
    symbols: list[SymbolRecord]


class TrackRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    computed_at: datetime
    price_source: str
    horizons: list[int]
    min_sample: int
    roles: list[RoleRecord]
    skipped_symbols: list[str]
    first_entry_day: date | None = None
    last_entry_day: date | None = None
