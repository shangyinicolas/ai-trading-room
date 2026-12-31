"""Alpaca news over one WebSocket connection (free on a paper account).

Alpaca allows about one stream connection per account, so there is exactly one
and the supervisor reconnects it with backoff. After each connect a short REST
read fills whatever arrived while it was down.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from pydantic import SecretStr

from core.clock import Clock
from newswatch.fetch import Fetcher
from newswatch.models import Category, NewsItem
from newswatch.parsers import AlpacaNews, alpaca_news, parse_alpaca_rest
from newswatch.sources.base import Sink, SourceHealth

logger = logging.getLogger(__name__)

STREAM_URL = "wss://stream.data.alpaca.markets/v1beta1/news"
REST_URL = "https://data.alpaca.markets/v1beta1/news"
HANDSHAKE_TIMEOUT_S = 15.0
MAX_FRAME_BYTES = 1_000_000

_ERRORS = {
    401: "not authenticated",
    402: "authentication failed (check the key and secret)",
    404: "authentication timed out",
    406: "connection limit exceeded (another stream is open on this account)",
    409: "insufficient subscription",
    500: "server error",
}


class Socket(Protocol):
    async def send(self, message: str) -> None: ...

    async def recv(self) -> str | bytes: ...


type Connector = Callable[[str], AbstractAsyncContextManager[Socket]]


class StreamError(Exception):
    """Alpaca sent an error frame or an unexpected handshake."""


def websocket_connector() -> Connector:
    from websockets.asyncio.client import connect

    def make(url: str) -> AbstractAsyncContextManager[Socket]:
        return connect(
            url,
            max_size=MAX_FRAME_BYTES,
            open_timeout=HANDSHAKE_TIMEOUT_S,
            ping_interval=20,
            ping_timeout=20,
        )

    return make


def _frames(raw: str | bytes) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as error:
        raise StreamError("frame was not JSON") from error
    frames = data if isinstance(data, list) else [data]
    return [frame for frame in frames if isinstance(frame, dict)]


def _raise_if_error(frame: dict[str, Any]) -> None:
    if frame.get("T") != "error":
        return
    code = frame.get("code")
    meaning = _ERRORS.get(code, "") if isinstance(code, int) else ""
    raise StreamError(f"stream error {code}: {meaning or str(frame.get('msg'))[:60]}")


class AlpacaNewsSource:
    name = "alpaca"

    def __init__(
        self,
        key_id: SecretStr | None,
        secret: SecretStr | None,
        clock: Clock,
        *,
        connector: Connector | None = None,
        fetcher: Fetcher | None = None,
        backfill_items: int = 20,
    ) -> None:
        self.health = SourceHealth(name=self.name)
        self._key_id = key_id
        self._secret = secret
        self._clock = clock
        self._connector = connector or websocket_connector()
        self._fetcher = fetcher
        self._backfill = backfill_items

    def _item(self, news: AlpacaNews) -> NewsItem:
        return NewsItem(
            item_id=f"{self.name}:{news.native_id}",
            source=self.name,
            category=Category.STOCK,
            headline=news.headline,
            summary=news.summary,
            symbols=news.symbols,
            url=news.url,
            published_at=news.created_at,
            fetched_at=self._clock.now(),
        )

    async def _next(self, socket: Socket) -> list[dict[str, Any]]:
        async with asyncio.timeout(HANDSHAKE_TIMEOUT_S):
            frames = _frames(await socket.recv())
        for frame in frames:
            _raise_if_error(frame)
        return frames

    async def _expect(self, socket: Socket, kind: str, wanted: str) -> None:
        for frame in await self._next(socket):
            if frame.get("T") == kind and (
                kind != "success" or frame.get("msg") == wanted
            ):
                return
        raise StreamError(f"expected {wanted or kind} from the stream")

    async def _handshake(self, socket: Socket) -> None:
        if self._key_id is None or self._secret is None:
            raise StreamError("ALPACA_KEY_ID and ALPACA_SECRET are not set in .env")
        await self._expect(socket, "success", "connected")
        await socket.send(
            json.dumps(
                {
                    "action": "auth",
                    "key": self._key_id.get_secret_value(),
                    "secret": self._secret.get_secret_value(),
                }
            )
        )
        await self._expect(socket, "success", "authenticated")
        await socket.send(json.dumps({"action": "subscribe", "news": ["*"]}))
        await self._expect(socket, "subscription", "")

    async def _fill_gap(self, sink: Sink) -> None:
        if (
            self._fetcher is None
            or self._backfill == 0
            or self._key_id is None
            or self._secret is None
        ):
            return
        try:
            result = await self._fetcher.get(
                REST_URL,
                params={"limit": str(self._backfill), "sort": "desc"},
                headers={
                    "APCA-API-KEY-ID": self._key_id.get_secret_value(),
                    "APCA-API-SECRET-KEY": self._secret.get_secret_value(),
                },
            )
            items = [self._item(news) for news in parse_alpaca_rest(result.body)]
        except Exception as error:
            # The stream still works; a missed gap is not worth dropping it.
            logger.warning("alpaca backfill failed: %s", type(error).__name__)
            return
        self.health.saw(items, live=False)
        await sink(items)

    async def run(self, sink: Sink) -> None:
        async with self._connector(STREAM_URL) as socket:
            await self._handshake(socket)
            self.health.ok(self._clock.now())
            await self._fill_gap(sink)
            while True:
                items: list[NewsItem] = []
                for frame in _frames(await socket.recv()):
                    _raise_if_error(frame)
                    if frame.get("T") != "n":
                        continue
                    news = alpaca_news(frame)
                    if news is None:
                        continue
                    try:
                        items.append(self._item(news))
                    except ValueError:
                        logger.warning("alpaca item skipped: failed validation")
                if items:
                    self.health.saw(items)
                    self.health.ok(self._clock.now())
                    await sink(items)
