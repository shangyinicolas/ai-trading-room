"""Shapes passed between the news sources, the hub, the triage and the waker.

Headlines and summaries come from outside and are untrusted: they are data to
read, never instructions (prompt injection).
"""

import hashlib
import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from core.clock import require_aware

AwareDatetime = Annotated[datetime, AfterValidator(require_aware)]
SymbolText = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.]{0,9}$")]

MAX_HEADLINE_CHARS = 300
MAX_SUMMARY_CHARS = 1000
MAX_LOCAL_HEADLINE_CHARS = 80


class Category(StrEnum):
    STOCK = "stock"
    MACRO = "macro"
    POLICY = "policy"
    EARNINGS = "earnings"
    CALENDAR = "calendar"


class NewsItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: Annotated[str, Field(min_length=1, max_length=200)]
    """``<source>:<id from the source>``; unique across sources."""
    source: str
    category: Category
    headline: Annotated[str, Field(min_length=1, max_length=MAX_HEADLINE_CHARS)]
    summary: Annotated[str, Field(max_length=MAX_SUMMARY_CHARS)] = ""
    symbols: tuple[SymbolText, ...] = ()
    url: str | None = None
    published_at: AwareDatetime
    fetched_at: AwareDatetime
    official: bool = False
    """From a government or central bank feed; macro and policy items of an
    official source always reach the triage."""


class Scope(StrEnum):
    MARKET = "market"
    SECTOR = "sector"
    SYMBOL = "symbol"


class Direction(StrEnum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
    UNCLEAR = "unclear"


class Urgency(StrEnum):
    NOW = "now"
    TODAY = "today"
    WATCH = "watch"


type VerdictOrigin = Literal["llm", "rule"]


class Verdict(BaseModel):
    """One item's triage result, from the model or from the fail-safe rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    score: Annotated[int, Field(ge=0, le=10)]
    scope: Scope
    direction: Direction
    urgency: Urgency
    affected_symbols: tuple[SymbolText, ...] = ()
    reason: Annotated[str, Field(max_length=200)] = ""
    headline_local: (
        Annotated[str, Field(max_length=MAX_LOCAL_HEADLINE_CHARS)] | None
    ) = None
    """A short title for the push, written by the model; None for the
    fail-safe rules and for rows stored before it existed. Model output, so it is
    escaped when a message is built; it is never an instruction."""
    origin: VerdictOrigin = "llm"
    triaged_at: AwareDatetime | None = None


class StoredItem(BaseModel):
    """An item as read back from the store, with its verdict if it has one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item: NewsItem
    passed_filter: bool
    filter_reason: str
    verdict: Verdict | None = None


class AlertAction(StrEnum):
    NOTIFIED = "notified"
    MEETING = "meeting"
    HEADS_UP = "heads_up"
    """A scheduled event is near: pushed, but starts no meeting and does not
    count against the alert cap."""
    RECORDED = "recorded"
    """Scored high but nothing was sent (outside the window, a cap, or the
    budget); ``note`` says why."""


class Alert(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    alert_id: int | None = None
    item_id: str
    score: int
    action: AlertAction
    note: str
    meeting_id: str | None = None
    at: AwareDatetime


_WORDS = re.compile(r"[a-z0-9$%.]+")
_STOP = frozenset({"the", "a", "an", "of", "to", "in", "on", "for", "and", "at", "as"})


def headline_tokens(headline: str) -> frozenset[str]:
    return frozenset(
        word.strip(".")
        for word in _WORDS.findall(headline.lower())
        if word.strip(".") and word not in _STOP
    )


def headline_hash(headline: str) -> str:
    """Stable hash of the normalized headline; the same story with different
    case, punctuation or word order hashes the same."""
    key = " ".join(sorted(headline_tokens(headline)))
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def similarity(first: frozenset[str], second: frozenset[str]) -> float:
    """Jaccard similarity of two token sets (1.0 identical, 0.0 disjoint)."""
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


BriefingReason = Literal[
    "below_threshold",
    "not_urgent",
    "blocked_cooldown",
    "blocked_cap",
    "blocked_window",
    "blocked_budget",
    "check_declined",
    "not_escalated",
]
"""Why an item is waiting for the next meeting instead of having woken one."""


class BriefingEntry(BaseModel):
    """One queued item: the item, its verdict as copied when it was queued, and
    which meeting (if any) has shown it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    item: NewsItem
    score: int
    scope: Scope
    direction: Direction
    urgency: Urgency
    affected_symbols: tuple[str, ...] = ()
    reason: str = ""
    reason_queued: BriefingReason
    created_at: AwareDatetime
    consumed_by_meeting_id: str | None = None
    consumed_at: AwareDatetime | None = None

    @property
    def blocked(self) -> bool:
        """An urgent item that a gate held back; the one kind never dropped."""
        return self.reason_queued.startswith("blocked") or self.reason_queued in (
            "check_declined",
            "not_escalated",
        )
