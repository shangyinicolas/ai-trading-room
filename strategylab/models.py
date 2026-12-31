"""Shapes the strategy library hands out: today's signals and the ledger snapshot.

Ratios are fractions (0.02 for 2%), rounded floats like the track record;
prices handed to a role are Decimal.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

if TYPE_CHECKING:
    from strategylab.base import Strategy


class Style(StrEnum):
    TREND = "trend"
    BREAKOUT = "breakout"
    MOMENTUM = "momentum"
    MEAN_REVERSION = "mean_reversion"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class SourceInfo(_Frozen):
    title: str
    author: str
    url: str


class StrategyInfo(_Frozen):
    id: str
    name: str
    style: Style
    params: dict[str, float]
    live_since: date
    summary: str
    source: SourceInfo
    differs: str

    @classmethod
    def of(cls, strategy: "Strategy") -> "StrategyInfo":
        return cls(
            id=strategy.id,
            name=strategy.name,
            style=strategy.style,
            params=dict(strategy.params),
            live_since=strategy.live_since,
            summary=strategy.summary,
            source=SourceInfo(
                title=strategy.source.title,
                author=strategy.source.author,
                url=strategy.source.url,
            ),
            differs=strategy.differs,
        )


class Position(StrEnum):
    HOLD = "hold"
    FLAT = "flat"
    NOT_READY = "not_ready"


class Change(StrEnum):
    ENTERED = "entered"
    EXITED = "exited"


class StrategySignal(_Frozen):
    id: str
    name: str
    style: Style
    source: str
    """The TradingView script title and author."""
    position: Position
    """After today's close: hold from the next open, or stay flat."""
    change: Change | None
    """Set when today's close changed the position."""
    days_in_position: int
    level_usd: Decimal | None
    """The price that matters next (a stop, a trigger or a line), if any."""
    reason: str


class SignalsOut(_Frozen):
    symbol: str
    day: date | None
    """The session whose close the signals use."""
    strategies: list[StrategySignal]
    note: str
    as_of: datetime
    source: str


class Status(StrEnum):
    TRIAL = "trial"
    ACTIVE = "active"
    DEMOTED = "demoted"


class WindowStats(_Frozen):
    start: date | None
    end: date | None
    days: int
    total_return: float | None
    pool_return: float | None
    """Equal-weight buy and hold of the same pool over the same days."""
    spy_return: float | None
    max_drawdown: float | None
    avg_exposure: float | None
    """Average share of the pool held."""
    entries: int
    matured: int
    """Entries whose 5 sessions after the fill have passed."""
    hits: int
    """Matured entries that beat SPY over those 5 sessions."""
    hit_rate: float | None
    score: float | None
    """Total return over max drawdown (drawdown floored at 1%)."""


class StrategyRecord(_Frozen):
    info: StrategyInfo
    status: Status
    rank: int
    ranked_on: str
    """``live`` or ``backtest``: which window the rank used."""
    backtest: WindowStats
    live: WindowStats


class StrategyLabSnapshot(_Frozen):
    computed_at: datetime
    price_source: str
    cost_bps: float
    hit_horizon_days: int
    min_live_days: int
    min_entries: int
    demote_hit_rate: float
    symbols: list[str]
    skipped_symbols: list[str]
    strategies: list[StrategyRecord]
