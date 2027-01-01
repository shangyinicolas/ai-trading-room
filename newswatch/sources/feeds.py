"""Polling sources: Fed, White House, Federal Register, USTR and SEC EDGAR.

Every URL is fixed here. Conditional requests (ETag, If-Modified-Since) are used
wherever the server supports them, so an unchanged feed costs almost nothing.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Collection
from datetime import datetime

from core.clock import NEW_YORK, Clock
from newswatch.fetch import Fetcher, FetchError
from newswatch.models import Category, NewsItem
from newswatch.parsers import (
    Entry,
    FeedError,
    clean_text,
    parse_atom,
    parse_federal_register,
    parse_rss,
)
from newswatch.rules import WatchSets
from newswatch.sources.base import PollingSource, Sleeper

logger = logging.getLogger(__name__)

FED_URLS = {
    "monetary": "https://www.federalreserve.gov/feeds/press_monetary.xml",
    "all": "https://www.federalreserve.gov/feeds/press_all.xml",
}
FED_RETRY_S = 5.0
"""The Fed's site now and then answers one request with a 404 and the next one
normally, so a failed read is tried once more after this pause."""
WHITE_HOUSE_URL = "https://www.whitehouse.gov/presidential-actions/feed/"
FEDERAL_REGISTER_URL = "https://www.federalregister.gov/api/v1/documents.json"
USTR_URL = "https://ustr.gov/rss.xml"
SEC_CURRENT_URL = "https://www.sec.gov/cgi-bin/browse-edgar"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

ALLOWED_HOSTS = frozenset(
    {
        "www.federalreserve.gov",
        "www.whitehouse.gov",
        "www.federalregister.gov",
        "ustr.gov",
        "www.sec.gov",
        "www.bls.gov",
        "data.alpaca.markets",
    }
)


class _FeedSource(PollingSource):
    """A polling source with an ETag cache, turning entries into items."""

    def __init__(
        self,
        name: str,
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__(name, interval_s, clock, sleep)
        self._fetcher = fetcher
        self._etags: dict[str, tuple[str | None, str | None]] = {}

    async def _conditional(self, url: str) -> bytes | None:
        """The body, or None when the server says nothing changed."""
        etag, modified = self._etags.get(url, (None, None))
        result = await self._fetcher.get(url, etag=etag, last_modified=modified)
        if result.not_modified:
            return None
        self._etags[url] = (result.etag, result.last_modified)
        return result.body

    def _item(
        self,
        entry: Entry,
        category: Category,
        *,
        official: bool,
        symbols: tuple[str, ...] = (),
    ) -> NewsItem:
        now = self._clock.now()
        return NewsItem(
            item_id=f"{self.name}:{entry.native_id}"[:200],
            source=self.name,
            category=category,
            headline=entry.title,
            summary=entry.summary,
            symbols=symbols,
            url=entry.link,
            published_at=entry.published_at or now,
            fetched_at=now,
            official=official,
        )


class FedSource(_FeedSource):
    def __init__(
        self,
        feeds: Collection[str],
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__("fed", interval_s, fetcher, clock, sleep)
        self._urls = {feed: FED_URLS[feed] for feed in feeds if feed in FED_URLS}

    async def _entries(self, url: str) -> list[Entry]:
        try:
            body = await self._conditional(url)
        except FetchError as error:
            logger.info("fed feed failed, trying once more (%s)", error)
            await self._sleep(FED_RETRY_S)
            body = await self._conditional(url)
        if body is None:
            return []
        try:
            return parse_rss(body)
        except FeedError:
            # Unread, so the next poll must not be told "nothing changed".
            self._etags.pop(url, None)
            raise

    async def fetch(self) -> list[NewsItem]:
        """Each feed is read on its own: one failing must not lose what another
        just delivered, as that one would answer "not modified" next time."""
        items: list[NewsItem] = []
        failures: list[str] = []
        for feed, url in self._urls.items():
            try:
                entries = await self._entries(url)
            except (FetchError, FeedError) as error:
                failures.append(f"{feed}: {error}")
                continue
            items += [
                self._item(entry, Category.MACRO, official=True) for entry in entries
            ]
        note = "; ".join(failures)
        if failures and len(failures) == len(self._urls):
            raise FetchError(note)
        if note and note != self.health.note:
            logger.warning("fed: some feeds failed (%s)", note)
        self.health.note = note
        return items


class WhiteHouseSource(_FeedSource):
    def __init__(
        self,
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__("white_house", interval_s, fetcher, clock, sleep)

    async def fetch(self) -> list[NewsItem]:
        body = await self._conditional(WHITE_HOUSE_URL)
        if body is None:
            return []
        return [
            self._item(entry, Category.POLICY, official=True)
            for entry in parse_rss(body)
        ]


class UstrSource(_FeedSource):
    def __init__(
        self,
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__("ustr", interval_s, fetcher, clock, sleep)

    async def fetch(self) -> list[NewsItem]:
        body = await self._conditional(USTR_URL)
        if body is None:
            return []
        return [
            self._item(entry, Category.POLICY, official=True)
            for entry in parse_rss(body)
        ]


class FederalRegisterSource(PollingSource):
    """Presidential documents, and optionally trade notices (tariff duties)."""

    def __init__(
        self,
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        *,
        include_trade_notices: bool,
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__("federal_register", interval_s, clock, sleep)
        self._fetcher = fetcher
        self._queries: list[dict[str, str | list[str]]] = [
            {
                "per_page": "20",
                "order": "newest",
                "conditions[type][]": ["PRESDOCU"],
            }
        ]
        if include_trade_notices:
            self._queries.append(
                {
                    "per_page": "20",
                    "order": "newest",
                    "conditions[agencies][]": ["international-trade-administration"],
                }
            )

    async def fetch(self) -> list[NewsItem]:
        items: list[NewsItem] = []
        now = self._clock.now()
        today = now.astimezone(NEW_YORK).date()
        for index, query in enumerate(self._queries):
            result = await self._fetcher.get(FEDERAL_REGISTER_URL, params=query)
            for entry in parse_federal_register(result.body, today, now):
                # Trade notices are not the President's word: no automatic pass.
                items.append(
                    NewsItem(
                        item_id=f"{self.name}:{entry.native_id}",
                        source=self.name,
                        category=Category.POLICY,
                        headline=entry.title,
                        summary=entry.summary,
                        url=entry.link,
                        published_at=entry.published_at or now,
                        fetched_at=now,
                        official=index == 0,
                    )
                )
        return items


_ITEM_2_02 = re.compile(r"item\s*2\.02", re.IGNORECASE)
_SEC_TITLE = re.compile(r"^(?P<form>\S+)\s+-\s+(?P<company>.+?)\s+\((?P<cik>\d+)\)")


def sec_headline(title: str, summary: str) -> str:
    """'8-K - ACME Corp (000...) (Filer)' to 'ACME Corp filed 8-K (results of
    operations)' when the entry names Item 2.02."""
    found = _SEC_TITLE.match(title)
    form = found["form"] if found else "8-K"
    company = found["company"] if found else clean_text(title, 120)
    suffix = (
        " (item 2.02, results of operations)"
        if _ITEM_2_02.search(f"{title} {summary}")
        else ""
    )
    return f"{company} filed {form}{suffix}"


class SecEdgarSource(PollingSource):
    """Current 8-K filings of watched companies; needs a declared contact."""

    def __init__(
        self,
        interval_s: float,
        fetcher: Fetcher,
        clock: Clock,
        watch: Callable[[], Awaitable[WatchSets]],
        sleep: Sleeper = asyncio.sleep,
    ) -> None:
        super().__init__("sec_edgar", interval_s, clock, sleep)
        self._fetcher = fetcher
        self._watch = watch
        self._tickers: dict[int, str] = {}
        self._tickers_loaded: datetime | None = None

    async def _load_tickers(self) -> None:
        now = self._clock.now()
        if (
            self._tickers_loaded
            and (now - self._tickers_loaded).total_seconds() < 86400
        ):
            return
        result = await self._fetcher.get(SEC_TICKERS_URL)
        data = json.loads(result.body)
        mapping: dict[int, str] = {}
        rows = data.values() if isinstance(data, dict) else []
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("ticker"), str):
                cik = row.get("cik_str")
                if isinstance(cik, int):
                    mapping[cik] = row["ticker"].upper()
        self._tickers = mapping
        self._tickers_loaded = now

    async def fetch(self) -> list[NewsItem]:
        await self._load_tickers()
        result = await self._fetcher.get(
            SEC_CURRENT_URL,
            params={
                "action": "getcurrent",
                "type": "8-K",
                "count": "40",
                "output": "atom",
            },
        )
        watched = (await self._watch()).everything
        now = self._clock.now()
        items: list[NewsItem] = []
        for entry in parse_atom(result.body):
            found = _SEC_TITLE.match(entry.title)
            ticker = self._tickers.get(int(found["cik"])) if found else None
            if ticker is None or ticker not in watched:
                continue
            headline = sec_headline(entry.title, entry.summary)
            items.append(
                NewsItem(
                    item_id=f"{self.name}:{entry.native_id}"[:200],
                    source=self.name,
                    category=Category.STOCK,
                    headline=headline,
                    summary=entry.summary,
                    symbols=(ticker,),
                    url=entry.link,
                    published_at=entry.published_at or now,
                    fetched_at=now,
                    official=True,
                )
            )
        return items
