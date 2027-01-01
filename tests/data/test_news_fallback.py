"""News falls back from Yahoo to Alpaca. All data is fictional."""

import json

import pytest
from pydantic import SecretStr

from core.clock import FixedClock
from mcp_servers.data.alpaca_news import AlpacaNewsReader
from mcp_servers.data.fallback import FallbackNews
from mcp_servers.data.launch import server_params
from mcp_servers.data.models import News, NewsItem, Unavailable
from newswatch.fetch import FetchError
from newswatch.sources.alpaca import REST_URL
from tests.newswatch.helpers import NOW, FakeFetcher


class Scripted:
    def __init__(self, answer: News | Unavailable | Exception) -> None:
        self.answer = answer
        self.calls = 0

    async def news(self, symbol: str, limit: int) -> News | Unavailable:
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _news(source: str, *titles: str) -> News:
    return News.model_validate(
        {
            "symbol": "ACME",
            "items": tuple(
                NewsItem(
                    id=title,
                    title=title,
                    summary="",
                    publisher=None,
                    published_at=NOW,
                    url=None,
                )
                for title in titles
            ),
            "as_of": NOW,
            "source": source,
        }
    )


async def test_backup_is_not_asked_when_yahoo_has_news() -> None:
    backup = Scripted(_news("alpaca", "B"))
    answer = await FallbackNews(Scripted(_news("yfinance", "A")), backup).news(
        "ACME", 5
    )
    assert isinstance(answer, News)
    assert answer.source == "yfinance"
    assert backup.calls == 0


@pytest.mark.parametrize(
    "first",
    [
        Unavailable(reason="down", source="yfinance"),
        RuntimeError("broken"),
        _news("yfinance"),
    ],
)
async def test_backup_answers_when_yahoo_fails_or_is_empty(
    first: News | Unavailable | Exception,
) -> None:
    answer = await FallbackNews(Scripted(first), Scripted(_news("alpaca", "B"))).news(
        "ACME", 5
    )
    assert isinstance(answer, News)
    assert answer.source == "alpaca"


async def test_no_news_anywhere_is_an_empty_answer_not_a_failure() -> None:
    down = Scripted(Unavailable(reason="down", source="alpaca"))
    answer = await FallbackNews(Scripted(_news("yfinance")), down).news("ACME", 5)
    assert isinstance(answer, News)
    assert answer.items == ()


async def test_both_down_names_both_reasons() -> None:
    answer = await FallbackNews(
        Scripted(Unavailable(reason="slow", source="yfinance")),
        Scripted(Unavailable(reason="denied", source="alpaca")),
    ).news("ACME", 5)
    assert isinstance(answer, Unavailable)
    assert answer.reason == "yfinance: slow; alpaca: denied"


def _reader(fetcher: FakeFetcher) -> AlpacaNewsReader:
    return AlpacaNewsReader(
        SecretStr("key-x"), SecretStr("secret-x"), fetcher, FixedClock(NOW)
    )


async def test_alpaca_news_newest_first_with_its_own_symbol_spelling() -> None:
    rows = [
        {"id": 1, "headline": "Older", "created_at": "2026-12-07T10:00:00Z"},
        {
            "id": 2,
            "headline": "Newer",
            "created_at": "2026-12-08T10:00:00Z",
            "source": "wire",
        },
    ]
    fetcher = FakeFetcher({REST_URL: json.dumps({"news": rows}).encode()})
    answer = await _reader(fetcher).news("acm-b", 5)
    assert isinstance(answer, News)
    assert answer.symbol == "ACM-B"
    assert [item.title for item in answer.items] == ["Newer", "Older"]
    assert [item.publisher for item in answer.items] == ["wire", None]
    assert fetcher.calls[0]["params"]["symbols"] == "ACM.B"


@pytest.mark.parametrize("body", [FetchError("host answered 403"), b"not json"])
async def test_alpaca_failure_is_unavailable_and_shows_no_key(
    body: bytes | Exception,
) -> None:
    answer = await _reader(FakeFetcher({REST_URL: body})).news("ACME", 5)
    assert isinstance(answer, Unavailable)
    assert "secret-x" not in answer.reason


def test_only_the_news_server_is_given_the_alpaca_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ALPACA_KEY_ID", "key-x")
    monkeypatch.delenv("ALPACA_SECRET", raising=False)
    news = server_params("news").env or {}
    assert news["ALPACA_KEY_ID"] == "key-x"
    assert "ALPACA_SECRET" not in news
    assert "ALPACA_KEY_ID" not in (server_params("market-data").env or {})
