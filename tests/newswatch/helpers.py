"""Shared fakes and factories for the news monitor tests. All data is fictional."""

import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from core.clock import FixedClock
from newswatch.fetch import Fetched, FetchError
from newswatch.models import Category, NewsItem, headline_hash

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
"""A Tuesday, 10:00 in New York (inside the alert window)."""


def clock(at: datetime = NOW) -> FixedClock:
    return FixedClock(at)


def make_item(
    headline: str = "Acme Widgets announces a new factory",
    *,
    item_id: str | None = None,
    source: str = "alpaca",
    category: Category = Category.STOCK,
    symbols: tuple[str, ...] = ("ACME",),
    summary: str = "",
    official: bool = False,
    published_at: datetime | None = None,
    fetched_at: datetime | None = None,
) -> NewsItem:
    return NewsItem(
        item_id=item_id or f"{source}:{headline_hash(headline)[:8]}",
        source=source,
        category=category,
        headline=headline,
        summary=summary,
        symbols=symbols,
        published_at=published_at or NOW - timedelta(seconds=30),
        fetched_at=fetched_at or NOW,
        official=official,
    )


class FakeFetcher:
    """Answers GETs from a table of url to body (bytes), or an exception."""

    def __init__(self, answers: Mapping[str, bytes | Exception] | None = None) -> None:
        self.answers: dict[str, bytes | Exception] = dict(answers or {})
        self.calls: list[dict[str, Any]] = []
        self.etags: dict[str, str] = {}

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | list[str]] | None = None,
        headers: Mapping[str, str] | None = None,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> Fetched:
        self.calls.append(
            {
                "url": url,
                "params": dict(params or {}),
                "headers": dict(headers or {}),
                "etag": etag,
            }
        )
        answer = self.answers.get(url)
        if answer is None:
            raise FetchError(f"no answer scripted for {url}")
        if isinstance(answer, Exception):
            raise answer
        current = self.etags.get(url)
        if current is not None and etag == current:
            return Fetched(304, b"", etag, last_modified)
        return Fetched(200, answer, current)


class FakeSocket:
    """A scripted WebSocket: ``incoming`` frames are returned by recv in order."""

    def __init__(self, incoming: list[Any]) -> None:
        self._incoming = list(incoming)
        self.sent: list[dict[str, Any]] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))

    async def recv(self) -> str | bytes:
        if not self._incoming:
            raise ConnectionError("stream closed")
        frame = self._incoming.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return frame if isinstance(frame, str | bytes) else json.dumps(frame)


class FakeConnector:
    def __init__(self, *sockets: FakeSocket) -> None:
        self._sockets = list(sockets)
        self.urls: list[str] = []

    def __call__(self, url: str) -> "FakeConnection":
        self.urls.append(url)
        return FakeConnection(self._sockets.pop(0))


class FakeConnection:
    def __init__(self, socket: FakeSocket) -> None:
        self._socket = socket

    async def __aenter__(self) -> FakeSocket:
        return self._socket

    async def __aexit__(self, *exc: object) -> None:
        return None


class Sleeps:
    """Records requested sleeps without waiting."""

    def __init__(self) -> None:
        self.durations: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.durations.append(seconds)
