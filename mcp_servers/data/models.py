"""Market data shapes returned by the data MCP servers.

Every record names its source and when it was true, so a role's claim can be
traced back to the exact data it rests on.
"""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict

from core.clock import require_aware
from core.settings import StrictDecimal

Source = Literal["moomoo", "yfinance", "alpaca", "tradermonty", "broker", "apewisdom"]
AwareDatetime = Annotated[datetime, AfterValidator(require_aware)]


class _Data(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Unavailable(_Data):
    """A source could not answer; tools return this instead of failing."""

    unavailable: Literal[True] = True
    reason: str
    source: str


class QuoteSnapshot(_Data):
    symbol: str
    price_usd: StrictDecimal
    change_pct: StrictDecimal | None
    """Change since the previous close, as a fraction (0.012 for 1.2%)."""
    volume: int | None
    as_of: AwareDatetime
    source: Source


class Bar(_Data):
    day: date
    open_usd: StrictDecimal
    high_usd: StrictDecimal
    low_usd: StrictDecimal
    close_usd: StrictDecimal
    volume: int


class Bars(_Data):
    symbol: str
    bars: tuple[Bar, ...]
    as_of: AwareDatetime
    source: Source


class Fundamentals(_Data):
    symbol: str
    market_cap_usd: StrictDecimal | None
    trailing_pe: StrictDecimal | None
    forward_pe: StrictDecimal | None
    revenue_growth: StrictDecimal | None
    profit_margin: StrictDecimal | None
    debt_to_equity: StrictDecimal | None
    sector: str | None
    as_of: AwareDatetime
    source: Source


class NewsItem(_Data):
    id: str
    title: str
    summary: str
    publisher: str | None
    published_at: AwareDatetime
    url: str | None


class News(_Data):
    symbol: str
    items: tuple[NewsItem, ...]
    as_of: AwareDatetime
    source: Source


class RedditBuzz(_Data):
    """How much Reddit is talking about the symbol (heat, not direction)."""

    symbol: str
    listed: bool
    """False when the symbol is not among the tracked tickers: no buzz at all."""
    rank: int | None
    mentions_24h: int | None
    mentions_prev_24h: int | None
    upvotes_24h: int | None
    rank_prev_24h: int | None
    as_of: AwareDatetime
    source: Source
