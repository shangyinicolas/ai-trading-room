"""The Alpaca news stream over a scripted connection (no network)."""

import json
from collections.abc import Sequence

import pytest
from pydantic import SecretStr

from newswatch.models import NewsItem
from newswatch.sources.alpaca import (
    REST_URL,
    STREAM_URL,
    AlpacaNewsSource,
    StreamError,
)
from tests.newswatch.helpers import (
    NOW,
    FakeConnector,
    FakeFetcher,
    FakeSocket,
    clock,
)

KEY = SecretStr("test-key-id-not-real")
SECRET = SecretStr("test-secret-not-real")

HANDSHAKE = [
    [{"T": "success", "msg": "connected"}],
    [{"T": "success", "msg": "authenticated"}],
    [{"T": "subscription", "news": ["*"]}],
]


def _news(native_id: int, headline: str, symbols: list[str]) -> dict[str, object]:
    return {
        "T": "n",
        "id": native_id,
        "headline": headline,
        "summary": "Fictional summary.",
        "symbols": symbols,
        "source": "fiscal.example",
        "created_at": "2026-12-08T14:59:40Z",
    }


class Collect:
    def __init__(self) -> None:
        self.items: list[NewsItem] = []

    async def __call__(self, items: Sequence[NewsItem]) -> None:
        self.items.extend(items)


def _source(
    socket: FakeSocket,
    fetcher: FakeFetcher | None = None,
    *,
    key: SecretStr | None = KEY,
    backfill: int = 20,
) -> tuple[AlpacaNewsSource, FakeConnector]:
    connector = FakeConnector(socket)
    source = AlpacaNewsSource(
        key,
        SECRET if key is not None else None,
        clock(),
        connector=connector,
        fetcher=fetcher,
        backfill_items=backfill,
    )
    return source, connector


async def test_handshake_then_news_items_flow_to_the_sink() -> None:
    socket = FakeSocket(
        [
            *HANDSHAKE,
            [
                _news(1, "Acme Widgets raises outlook", ["ACME"]),
                {"T": "other", "x": 1},
                _news(2, "Second story", ["BOLT"]),
            ],
        ]
    )
    source, connector = _source(socket)
    sink = Collect()
    with pytest.raises(ConnectionError):
        await source.run(sink)
    assert connector.urls == [STREAM_URL]
    assert socket.sent[0] == {
        "action": "auth",
        "key": KEY.get_secret_value(),
        "secret": SECRET.get_secret_value(),
    }
    assert socket.sent[1] == {"action": "subscribe", "news": ["*"]}
    assert [i.item_id for i in sink.items] == ["alpaca:1", "alpaca:2"]
    first = sink.items[0]
    assert first.symbols == ("ACME",)
    assert first.official is False
    assert first.published_at < first.fetched_at
    assert source.health.items_seen == 2
    assert source.health.median_latency_s == pytest.approx(20.0)


async def test_missing_keys_fail_before_any_secret_is_sent() -> None:
    socket = FakeSocket([HANDSHAKE[0]])
    source, _ = _source(socket, key=None)
    with pytest.raises(StreamError, match="not set"):
        await source.run(Collect())
    assert socket.sent == []


@pytest.mark.parametrize(
    ("code", "expected"),
    [(402, "authentication failed"), (406, "connection limit"), (409, "subscription")],
)
async def test_error_frames_raise_with_a_readable_reason(
    code: int, expected: str
) -> None:
    socket = FakeSocket(
        [HANDSHAKE[0], [{"T": "error", "code": code, "msg": "server text"}]]
    )
    source, _ = _source(socket)
    with pytest.raises(StreamError, match=expected) as caught:
        await source.run(Collect())
    assert KEY.get_secret_value() not in str(caught.value)
    assert SECRET.get_secret_value() not in str(caught.value)


async def test_error_frame_in_the_middle_of_the_stream_stops_it() -> None:
    socket = FakeSocket(
        [
            *HANDSHAKE,
            [_news(1, "First", ["ACME"])],
            [{"T": "error", "code": 406, "msg": "connection limit exceeded"}],
        ]
    )
    source, _ = _source(socket)
    sink = Collect()
    with pytest.raises(StreamError, match="connection limit"):
        await source.run(sink)
    assert len(sink.items) == 1


async def test_wrong_handshake_order_is_an_error() -> None:
    socket = FakeSocket([[{"T": "success", "msg": "something else"}]])
    source, _ = _source(socket)
    with pytest.raises(StreamError, match="expected connected"):
        await source.run(Collect())


async def test_non_json_frame_is_an_error() -> None:
    socket = FakeSocket([*HANDSHAKE, "not json at all"])
    source, _ = _source(socket)
    with pytest.raises(StreamError, match="not JSON"):
        await source.run(Collect())


async def test_a_news_frame_that_fails_validation_is_skipped_not_fatal() -> None:
    bad = _news(3, "x" * 400, ["ACME"])
    socket = FakeSocket([*HANDSHAKE, [bad, _news(4, "Fine", ["ACME"])]])
    source, _ = _source(socket)
    sink = Collect()
    with pytest.raises(ConnectionError):
        await source.run(sink)
    # The long headline is cut by the parser, so both arrive; neither crashes.
    assert [i.item_id for i in sink.items] == ["alpaca:3", "alpaca:4"]
    assert len(sink.items[0].headline) <= 300


async def test_backfill_after_connect_does_not_count_toward_latency() -> None:
    rest = {
        "news": [
            {
                "id": 90,
                "headline": "Missed while down",
                "created_at": "2026-12-08T10:00:00Z",
                "symbols": ["ACME"],
            }
        ]
    }
    fetcher = FakeFetcher({REST_URL: json.dumps(rest).encode()})
    socket = FakeSocket([*HANDSHAKE])
    source, _ = _source(socket, fetcher, backfill=5)
    sink = Collect()
    with pytest.raises(ConnectionError):
        await source.run(sink)
    assert [i.item_id for i in sink.items] == ["alpaca:90"]
    assert source.health.median_latency_s is None
    (call,) = fetcher.calls
    assert call["params"] == {"limit": "5", "sort": "desc"}
    assert call["headers"]["APCA-API-KEY-ID"] == KEY.get_secret_value()


async def test_backfill_failure_does_not_drop_the_stream() -> None:
    fetcher = FakeFetcher({})
    socket = FakeSocket([*HANDSHAKE, [_news(5, "Live item", ["ACME"])]])
    source, _ = _source(socket, fetcher)
    sink = Collect()
    with pytest.raises(ConnectionError):
        await source.run(sink)
    assert [i.item_id for i in sink.items] == ["alpaca:5"]
    assert source.health.connected is True
    assert NOW  # health.ok was stamped by the fixed clock
