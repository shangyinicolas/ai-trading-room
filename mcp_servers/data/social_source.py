"""Social data: ApeWisdom's Reddit mention counts, which need no key.

Reddit's own API is closed to new personal apps, so Reddit is seen only through
these counts. Any failure becomes an Unavailable
answer instead of an exception.
"""

import logging

import httpx

from core.clock import Clock
from mcp_servers.data.models import (
    RedditBuzz,
    Unavailable,
)

logger = logging.getLogger(__name__)

BUZZ_URL = "https://apewisdom.io/api/v1.0/filter/all-stocks/page/{page}"
_HEADERS = {"User-Agent": "ai-trading-room/0.1"}
_BUZZ_TTL_S = 600.0
_MAX_PAGES = 12


class SocialSource:
    def __init__(self, client: httpx.AsyncClient, *, clock: Clock) -> None:
        self._client = client
        self._clock = clock
        self._buzz: dict[str, dict[str, object]] = {}
        self._buzz_at: float | None = None

    async def _load_buzz(self) -> str | None:
        """Refresh the ranking table when stale; an error text when it fails."""
        now = self._clock.now().timestamp()
        if self._buzz_at is not None and now - self._buzz_at < _BUZZ_TTL_S:
            return None
        table: dict[str, dict[str, object]] = {}
        try:
            page, pages = 1, 1
            while page <= min(pages, _MAX_PAGES):
                response = await self._client.get(
                    BUZZ_URL.format(page=page), headers=_HEADERS
                )
                response.raise_for_status()
                body = response.json()
                pages = int(body.get("pages", 1))
                for row in body.get("results", []):
                    table[str(row["ticker"]).upper()] = row
                page += 1
        except Exception as error:
            logger.warning("apewisdom failed: %s", error)
            return str(error)
        self._buzz, self._buzz_at = table, now
        return None

    async def reddit_buzz(self, symbol: str) -> RedditBuzz | Unavailable:
        symbol = symbol.strip().upper()
        failure = await self._load_buzz()
        if failure is not None and not self._buzz:
            return Unavailable(reason=failure, source="apewisdom")
        row = self._buzz.get(symbol)
        as_of = self._clock.now()
        if row is None:
            return RedditBuzz(
                symbol=symbol,
                listed=False,
                rank=None,
                mentions_24h=None,
                mentions_prev_24h=None,
                upvotes_24h=None,
                rank_prev_24h=None,
                as_of=as_of,
                source="apewisdom",
            )

        def whole(key: str) -> int | None:
            value = row.get(key)
            return None if value is None else int(str(value))

        return RedditBuzz(
            symbol=symbol,
            listed=True,
            rank=whole("rank"),
            mentions_24h=whole("mentions"),
            mentions_prev_24h=whole("mentions_24h_ago"),
            upvotes_24h=whole("upvotes"),
            rank_prev_24h=whole("rank_24h_ago"),
            as_of=as_of,
            source="apewisdom",
        )
