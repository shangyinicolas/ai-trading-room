"""The rule filter: which items are worth a model's time (no LLM)."""

import re
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from newswatch.models import Category, NewsItem
from newswatch.settings import FilterSettings

OFFICIAL_CATEGORIES = frozenset({Category.MACRO, Category.POLICY, Category.CALENDAR})
_HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class WatchSets:
    """The symbols that matter today."""

    holdings: frozenset[str] = frozenset()
    listed: frozenset[str] = frozenset()
    benchmarks: frozenset[str] = frozenset()
    mega_caps: frozenset[str] = frozenset()

    @property
    def tradable(self) -> frozenset[str]:
        """Symbols a news meeting may be started with."""
        return self.holdings | self.listed | self.benchmarks

    @property
    def everything(self) -> frozenset[str]:
        return self.tradable | self.mega_caps


@dataclass(frozen=True)
class Decision:
    passed: bool
    reason: str
    priority: int = 0
    """2 for held names, earnings of held names and official macro items; 1 for
    other matches; 0 for none."""


def keyword_pattern(terms: Collection[str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    body = "|".join(rf"\b{re.escape(term.lower())}\b" for term in terms)
    return re.compile(body, re.IGNORECASE)


class RuleFilter:
    def __init__(self, settings: FilterSettings) -> None:
        self._settings = settings
        self._keywords = keyword_pattern(settings.keywords)
        self._passed: deque[datetime] = deque()

    def _recent(self, now: datetime) -> int:
        while self._passed and now - self._passed[0] >= _HOUR:
            self._passed.popleft()
        return len(self._passed)

    def _match(self, item: NewsItem, watch: WatchSets) -> Decision:
        symbols = set(item.symbols)
        if item.official and item.category in OFFICIAL_CATEGORIES:
            return Decision(True, "official macro or policy item", 2)
        if symbols & watch.holdings:
            return Decision(True, "names a held symbol", 2)
        if item.category is Category.EARNINGS and symbols & watch.listed:
            return Decision(True, "earnings of a listed symbol", 1)
        if symbols & watch.listed:
            return Decision(True, "names a listed symbol", 1)
        if symbols & (watch.benchmarks | watch.mega_caps):
            return Decision(True, "names a benchmark or mega cap", 1)
        text = f"{item.headline} {item.summary}"
        if self._keywords is not None and self._keywords.search(text):
            return Decision(True, "macro keyword", 1)
        return Decision(False, "no watched symbol or keyword")

    def decide(self, item: NewsItem, watch: WatchSets, now: datetime) -> Decision:
        """Pass or drop one item; the hourly cap counts every item let through."""
        found = self._match(item, watch)
        if not found.passed:
            return found
        sent = self._recent(now)
        cap = self._settings.max_per_hour
        if sent >= cap and (
            found.priority < 2 or sent >= cap * self._settings.hard_cap_factor
        ):
            return Decision(False, "hourly rate cap")
        self._passed.append(now)
        return found

    def high_impact(self, item: NewsItem) -> bool:
        """Whether the item holds a keyword that deserves the fail-safe score."""
        pattern = keyword_pattern(self._settings.high_impact_keywords)
        return pattern is not None and bool(
            pattern.search(f"{item.headline} {item.summary}")
        )
