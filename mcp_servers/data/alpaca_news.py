"""Company news from Alpaca: the backup when Yahoo has none or cannot answer.

One REST read per question with the news monitor's keys (a free paper account is
enough). It does not touch the monitor's stream, of which Alpaca allows only one.
"""

import logging

from pydantic import SecretStr

from core.clock import UTC, Clock
from mcp_servers.data.models import News, NewsItem, Unavailable
from newswatch.fetch import Fetcher, FetchError
from newswatch.parsers import FeedError, parse_alpaca_rest
from newswatch.sources.alpaca import REST_URL

logger = logging.getLogger(__name__)
_SOURCE = "alpaca"
ALPACA_NEWS_HOSTS = frozenset({"data.alpaca.markets"})
_MAX_LIMIT = 50


class AlpacaNewsReader:
    def __init__(
        self, key_id: SecretStr, secret: SecretStr, fetcher: Fetcher, clock: Clock
    ) -> None:
        self._key_id = key_id
        self._secret = secret
        self._fetcher = fetcher
        self._clock = clock

    async def news(self, symbol: str, limit: int) -> News | Unavailable:
        symbol = symbol.strip().upper()
        try:
            result = await self._fetcher.get(
                REST_URL,
                params={
                    # Yahoo writes share classes as BRK-B, Alpaca as BRK.B.
                    "symbols": symbol.replace("-", "."),
                    "limit": str(max(1, min(limit, _MAX_LIMIT))),
                    "sort": "desc",
                },
                headers={
                    "APCA-API-KEY-ID": self._key_id.get_secret_value(),
                    "APCA-API-SECRET-KEY": self._secret.get_secret_value(),
                },
            )
            found = parse_alpaca_rest(result.body)
        except (FetchError, FeedError) as error:
            logger.warning("alpaca news for %s failed: %s", symbol, error)
            return Unavailable(reason=f"news failed: {error}", source=_SOURCE)
        found.sort(key=lambda item: item.created_at, reverse=True)
        return News(
            symbol=symbol,
            items=tuple(
                NewsItem(
                    id=item.native_id,
                    title=item.headline,
                    summary=item.summary,
                    publisher=item.source or None,
                    published_at=item.created_at.astimezone(UTC),
                    url=item.url,
                )
                for item in found[:limit]
            ),
            as_of=self._clock.now(),
            source=_SOURCE,
        )
