"""News monitor settings (config/local/newswatch.yaml).

Source URLs are fixed in the code, not in this file, so a config change can
never point a fetch at an arbitrary address. Secrets (the Alpaca keys) live in
.env; the one personal string here, ``contact``, is declared to SEC and BLS and
never leaves the machine except in their User-Agent header.
"""

import re
from datetime import time
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from newswatch.models import SymbolText

Term = Annotated[str, Field(min_length=1, max_length=100)]
"""One keyword or title phrase; the page cannot save an empty or huge one."""


class _Settings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True
    )


class PollSettings(_Settings):
    enabled: bool = True
    """Fetch this source."""
    interval_s: Annotated[float, Field(ge=10, le=86400)] = 300.0
    """Seconds between polls; official sites ask for polite polling."""


class AlpacaSettings(_Settings):
    enabled: bool = True
    """Alpaca news WebSocket (free on a paper account; keys in .env)."""
    backfill_items: Annotated[int, Field(ge=0, le=50)] = 20
    """Items fetched over REST after each (re)connect to cover a gap."""


class FedSettings(PollSettings):
    interval_s: Annotated[float, Field(ge=10, le=86400)] = 60.0
    """Seconds between polls of the Fed feeds."""
    feeds: tuple[Literal["monetary", "all"], ...] = ("monetary", "all")
    """monetary is FOMC and rate items; all adds speeches and other releases."""


class WhiteHouseSettings(PollSettings):
    interval_s: Annotated[float, Field(ge=60, le=86400)] = 300.0
    """The feed is about 500 KB; polled with ETag so an unchanged feed is cheap."""


class FederalRegisterSettings(PollSettings):
    interval_s: Annotated[float, Field(ge=60, le=86400)] = 300.0
    """Seconds between polls of the Federal Register."""
    include_trade_notices: bool = False
    """Also read International Trade Administration notices. Many are routine
    duty orders, so they pass the filter only on a tariff keyword."""


class UstrSettings(PollSettings):
    enabled: bool = False
    """Off: the feed answered 200 on 2026-12-05 but its newest items were years old."""
    interval_s: Annotated[float, Field(ge=60, le=86400)] = 600.0
    """Seconds between polls of the USTR feed."""


class SecSettings(PollSettings):
    enabled: bool = False
    """Needs ``contact``; SEC returns 403 to a request that declares none."""
    interval_s: Annotated[float, Field(ge=30, le=86400)] = 60.0
    """SEC allows 10 requests a second; one request a minute is far below."""


class BlsSettings(_Settings):
    enabled: bool = False
    """Needs ``contact``; BLS returns 403 to a request that declares none."""
    refresh_minutes: Annotated[int, Field(ge=30, le=1440)] = 360
    """How often the release calendar is fetched again."""
    lead_minutes: Annotated[int, Field(ge=1, le=240)] = 30
    """Heads-up this long before a high-impact release."""
    high_impact: tuple[Term, ...] = (
        "Employment Situation",
        "Consumer Price Index",
        "Producer Price Index",
        "Job Openings and Labor Turnover",
        "Employment Cost Index",
    )
    """A release whose title contains one of these gets a heads-up."""


class SourcesSettings(_Settings):
    alpaca: AlpacaSettings = AlpacaSettings()
    """Alpaca news stream (needs keys in .env)."""
    fed: FedSettings = FedSettings()
    """Federal Reserve press releases."""
    white_house: WhiteHouseSettings = WhiteHouseSettings()
    """White House presidential actions."""
    federal_register: FederalRegisterSettings = FederalRegisterSettings()
    """Federal Register notices."""
    ustr: UstrSettings = UstrSettings()
    """US Trade Representative press releases."""
    sec_edgar: SecSettings = SecSettings()
    """SEC EDGAR current filings (needs contact)."""
    bls: BlsSettings = BlsSettings()
    """BLS release calendar (needs contact)."""


class EarningsSettings(_Settings):
    enabled: bool = True
    """Emit 'earnings today or tomorrow' items and tag results headlines."""
    check_every_minutes: Annotated[int, Field(ge=5, le=1440)] = 60
    """How often held and listed symbols are checked for a near earnings date."""
    days_ahead: Annotated[int, Field(ge=0, le=3)] = 1
    """0 alerts on the day only; 1 also the day before."""
    result_patterns: tuple[Annotated[str, Field(min_length=1, max_length=200)], ...] = (
        r"\breports? (?:first|second|third|fourth|q[1-4])",
        r"\bq[1-4] (?:eps|revenue|results|earnings)",
        r"\b(?:beats?|misses?|tops?) (?:estimates|expectations)",
        r"\beps\b",
        r"\bguidance\b",
        r"\b(?:raises?|lowers?|cuts?|boosts?) (?:[\w-]+ )?"
        r"(?:outlook|forecast|guidance)",
        r"\bresults of operations\b",
        r"\bitem 2\.02\b",
    )
    """Regular expressions (case-insensitive) that mark a headline as results."""

    @model_validator(mode="after")
    def _check_patterns(self) -> Self:
        for pattern in self.result_patterns:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as error:
                raise ValueError(f"not a regular expression: {pattern!r}") from error
        return self


class FilterSettings(_Settings):
    benchmarks: tuple[SymbolText, ...] = ("SPY", "QQQ", "IWM", "DIA")
    """Index ETFs; news naming one always passes."""
    mega_caps: tuple[SymbolText, ...] = (
        "AAPL",
        "MSFT",
        "NVDA",
        "AMZN",
        "GOOGL",
        "META",
        "TSLA",
    )
    """Names that move the whole market; news naming one passes."""
    keywords: tuple[Term, ...] = (
        "tariff",
        "fomc",
        "federal reserve",
        "rate cut",
        "rate hike",
        "interest rate",
        "cpi",
        "inflation",
        "nonfarm",
        "payrolls",
        "jobs report",
        "unemployment",
        "government shutdown",
        "sanction",
        "recession",
        "treasury yield",
        "debt ceiling",
        "emergency",
        "trade war",
        "executive order",
    )
    """A headline containing one (case-insensitive) passes even with no symbol."""
    high_impact_keywords: tuple[Term, ...] = (
        "tariff",
        "fomc",
        "rate cut",
        "rate hike",
        "interest rate",
        "federal funds",
        "nonfarm",
        "payrolls",
        "employment situation",
        "consumer price index",
        "government shutdown",
        "sanction",
        "national emergency",
    )
    """Official items with one of these get the fail-safe score when the model
    cannot be used; all other official items get a low one."""
    max_per_hour: Annotated[int, Field(ge=1, le=1000)] = 40
    """Most items sent to triage per hour; past it only held names, earnings and
    official macro items go on, up to a hard cap of this number times
    ``hard_cap_factor``."""
    hard_cap_factor: Annotated[int, Field(ge=1, le=10)] = 2
    """The hard hourly cap for held names, earnings and official macro items is
    ``max_per_hour`` times this."""


class TriageSettings(_Settings):
    model: str | None = None
    """A model priced in pricing.yaml. Empty uses the cheapest one priced there."""
    batch_size: Annotated[int, Field(ge=1, le=20)] = 8
    """Most items judged in one call."""
    batch_wait_s: Annotated[float, Field(ge=0, le=300)] = 20.0
    """How long items wait to fill a batch; an official macro item goes at once."""
    timeout_s: Annotated[float, Field(ge=5, le=300)] = 45.0
    """Longest wait for one triage call."""
    daily_budget_usd: Annotated[Decimal, Field(gt=0)] = Decimal("1.00")
    """Triage spend cap per New York day, on top of the shared LLM budgets."""
    fail_safe_score: Annotated[int, Field(ge=0, le=10)] = 8
    """Score of a high-impact official item when the model cannot be used."""
    default_rule_score: Annotated[int, Field(ge=0, le=10)] = 3
    """Score the rules give any other item when the model cannot be used."""
    max_listed_symbols: Annotated[int, Field(ge=1, le=200)] = 30
    """Most symbols per group (held, listed, benchmarks) named in the triage
    prompt; a cap on prompt size."""

    @model_validator(mode="after")
    def _check_scores(self) -> Self:
        if self.default_rule_score > self.fail_safe_score:
            raise ValueError("need default_rule_score <= fail_safe_score")
        return self


class WakerSettings(_Settings):
    threshold: Annotated[int, Field(ge=1, le=10)] = 8
    """Minimum score to alert."""
    urgencies: tuple[Literal["now", "today"], ...] = ("now", "today")
    """Only these urgencies may alert."""
    window_start: time = time(4, 0)
    """New York time alerts may start (US pre-market opens at 4:00)."""
    window_end: time = time(16, 0)
    """New York time alerts stop."""
    trading_days_only: bool = True
    """Alert only on US trading days."""
    cooldown_minutes: Annotated[int, Field(ge=0, le=720)] = 30
    """Minimum gap between two alerts."""
    max_per_day: Annotated[int, Field(ge=1, le=50)] = 6
    """Most alerts per New York day. The shared daily and monthly LLM budgets
    are the real limit; this only keeps a burst of news from turning into a
    burst of meetings."""
    briefing_threshold: Annotated[int, Field(ge=1, le=10)] = 5
    """Minimum score for an item that woke nothing to wait for the next
    meeting. Urgent items a gate held back always wait, whatever their score."""
    same_story_similarity: Annotated[float, Field(gt=0, le=1)] = 0.6
    """A headline this similar to one already alerted today is the same story."""
    notify: bool = True
    """Push a message when an alert fires: the headline, why it matters and what
    the room is doing about it."""
    push_wait_s: Annotated[float, Field(ge=0.1, le=120)] = 15.0
    """The push for an alert waits for the manager's check, so it can say whether
    a meeting is coming. If the check has not answered after this many seconds
    the push goes out saying the room is still deciding."""
    meeting_kinds: tuple[Annotated[str, Field(min_length=1, max_length=40)], ...] = (
        "news",
        "lite",
    )
    """Meeting kinds to start on an escalation; the first one meeting.yaml has."""
    max_symbols: Annotated[int, Field(ge=1, le=10)] = 3
    """Most symbols a news meeting is started with."""

    @model_validator(mode="after")
    def _check_window(self) -> Self:
        if not self.window_start < self.window_end:
            raise ValueError("need window_start < window_end")
        if self.briefing_threshold > self.threshold:
            # An item that scores at least the wake threshold alerts (or waits
            # because a gate held it); a briefing bar above it would never be
            # reached by an item that only waits for the next meeting.
            raise ValueError("need briefing_threshold <= threshold")
        return self


class BriefingSettings(_Settings):
    max_items: Annotated[int, Field(ge=1, le=30)] = 8
    """Most queued items a meeting is shown, by score then recency; the rest
    wait for the next meeting."""
    expire_hours: Annotated[int, Field(ge=1, le=168)] = 18
    """Queued items nobody has seen are dropped after this long. Items a
    meeting has shown stay as history for the usual retention."""


class NewsWatchSettings(_Settings):
    enabled: bool = False
    """Run the monitor inside the backend."""
    contact: SecretStr | None = None
    """A contact string for SEC and BLS (they ask automated clients to declare
    one in the User-Agent). Personal: set it only in config/local."""
    max_item_age_minutes: Annotated[int, Field(ge=1, le=1440)] = 120
    """Older items are stored but never triaged (feeds repeat old entries)."""
    retention_days: Annotated[int, Field(ge=1, le=90)] = 14
    """Stored items older than this are deleted."""
    near_duplicate_minutes: Annotated[int, Field(ge=1, le=1440)] = 180
    """Window in which similar headlines count as the same story."""
    near_duplicate_similarity: Annotated[float, Field(gt=0, le=1)] = 0.8
    """Headlines this similar within the window are the same story."""
    exact_duplicate_hours: Annotated[int, Field(ge=1, le=168)] = 24
    """The same normalized headline within this many hours is a duplicate."""
    queue_size: Annotated[int, Field(ge=10, le=5000)] = 500
    """Items waiting for triage; past it new ones are dropped and counted."""
    purge_every_minutes: Annotated[int, Field(ge=1, le=1440)] = 60
    """How often retention and the briefing expiry run."""
    holdings_cache_s: Annotated[int, Field(ge=5, le=600)] = 60
    """Holdings and the consideration list are read from the broker and the
    store at most this often while news arrives."""
    fetch_timeout_s: Annotated[float, Field(ge=2, le=120)] = 20.0
    """Longest wait for one source fetch."""
    backoff_start_s: Annotated[float, Field(ge=1, le=600)] = 5.0
    """First wait after a source fails; it doubles each failure."""
    backoff_max_s: Annotated[float, Field(ge=5, le=3600)] = 300.0
    """Longest wait between restarts of a failing source."""
    sources: SourcesSettings = SourcesSettings()
    """Which news sources run and how often they poll."""
    earnings: EarningsSettings = EarningsSettings()
    """Earnings-day items and results headlines."""
    filter: FilterSettings = FilterSettings()
    """The rule filter that decides what a model judges."""
    triage: TriageSettings = TriageSettings()
    """The model that scores each item."""
    waker: WakerSettings = WakerSettings()
    """When a scored item alerts you or starts a meeting."""
    briefing: BriefingSettings = BriefingSettings()
    """Items that wait for the next meeting."""

    @model_validator(mode="after")
    def _check_backoff(self) -> Self:
        if self.backoff_start_s > self.backoff_max_s:
            raise ValueError("need backoff_start_s <= backoff_max_s")
        return self

    @property
    def contact_text(self) -> str | None:
        if self.contact is None:
            return None
        text = self.contact.get_secret_value().strip()
        return text or None
