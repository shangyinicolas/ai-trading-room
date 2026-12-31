"""ApeWisdom Reddit buzz."""

from datetime import UTC, datetime
from typing import Any

import httpx

from core.clock import FixedClock
from mcp_servers.data.models import RedditBuzz, Unavailable
from mcp_servers.data.social_source import SocialSource

NOW = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


def _source(handler: Any) -> SocialSource:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SocialSource(client, clock=FixedClock(NOW))


def _buzz_handler(request: httpx.Request) -> httpx.Response:
    page = int(request.url.path.rsplit("/", 1)[1])
    rows = {
        1: [
            {
                "rank": 1,
                "ticker": "NVDA",
                "mentions": 500,
                "upvotes": 900,
                "rank_24h_ago": 1,
                "mentions_24h_ago": 1000,
            }
        ],
        2: [
            {
                "rank": 75,
                "ticker": "SO",
                "mentions": 5,
                "upvotes": 8,
                "rank_24h_ago": 112,
                "mentions_24h_ago": 6,
            }
        ],
    }[page]
    return httpx.Response(200, json={"pages": 2, "results": rows})


async def test_buzz_reads_every_page_and_says_when_a_symbol_is_not_listed() -> None:
    source = _source(_buzz_handler)
    listed = await source.reddit_buzz("so")
    assert isinstance(listed, RedditBuzz)
    assert (listed.listed, listed.rank, listed.mentions_24h) == (True, 75, 5)
    assert listed.mentions_prev_24h == 6
    quiet = await source.reddit_buzz("CMCSA")
    assert isinstance(quiet, RedditBuzz)
    assert quiet.listed is False
    assert quiet.rank is None


async def test_buzz_failure_is_an_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    assert isinstance(await _source(handler).reddit_buzz("SO"), Unavailable)
