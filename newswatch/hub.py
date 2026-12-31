"""The hub: classify, deduplicate, filter and store what the sources deliver."""

import logging
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from core.clock import Clock
from newswatch.earnings import EarningsClassifier, WatchProvider
from newswatch.models import NewsItem, headline_hash, headline_tokens, similarity
from newswatch.rules import Decision, RuleFilter
from newswatch.settings import NewsWatchSettings
from newswatch.store import NewsStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Candidate:
    """A new, fresh item that passed the rule filter and awaits triage."""

    item: NewsItem
    decision: Decision


class NewsHub:
    def __init__(
        self,
        store: NewsStore,
        settings: NewsWatchSettings,
        clock: Clock,
        watch: WatchProvider,
        classifier: EarningsClassifier,
        rules: RuleFilter,
    ) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock
        self._watch = watch
        self._classifier = classifier
        self._rules = rules
        self._window: deque[tuple[datetime, frozenset[str]]] = deque()
        self._warmed = False

    @property
    def _near_window(self) -> timedelta:
        return timedelta(minutes=self._settings.near_duplicate_minutes)

    async def _warm(self) -> None:
        if self._warmed:
            return
        self._warmed = True
        since = self._clock.now() - self._near_window
        for headline, at in await self._store.recent_headlines(since):
            self._window.append((at, headline_tokens(headline)))

    def _near_duplicate(self, item: NewsItem, now: datetime) -> bool:
        while self._window and now - self._window[0][0] > self._near_window:
            self._window.popleft()
        tokens = headline_tokens(item.headline)
        limit = self._settings.near_duplicate_similarity
        return any(similarity(tokens, seen) >= limit for _, seen in self._window)

    async def ingest(self, items: Sequence[NewsItem]) -> list[Candidate]:
        """Store each new item and return those worth a triage.

        Duplicates (same id, same normalized headline within a day, or a
        near-identical headline within the window) are dropped without being
        stored. Old items are stored but not returned.
        """
        await self._warm()
        now = self._clock.now()
        watch = await self._watch()
        max_age = timedelta(minutes=self._settings.max_item_age_minutes)
        fresh: list[Candidate] = []
        for original in items:
            item = self._classifier.classify(original)
            if await self._store.has_item(item.item_id):
                continue
            if await self._store.hash_seen_since(
                headline_hash(item.headline),
                now - timedelta(hours=self._settings.exact_duplicate_hours),
            ) or self._near_duplicate(item, now):
                continue
            if now - item.published_at > max_age:
                decision = Decision(False, "older than the max item age")
            else:
                decision = self._rules.decide(item, watch, now)
            if not await self._store.add_item(
                item, passed_filter=decision.passed, filter_reason=decision.reason
            ):
                continue
            self._window.append((now, headline_tokens(item.headline)))
            if decision.passed:
                fresh.append(Candidate(item, decision))
        return fresh
