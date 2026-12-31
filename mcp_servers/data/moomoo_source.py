"""Quotes and daily bars from moomoo OpenD (the user's own market data).

The moomoo SDK is synchronous and talks to a local OpenD process; one quote
context is kept open (OpenD allows at most 128 connections) and every call
runs in a worker thread. Any failure becomes Unavailable so the caller can
fall back to another source.

The SDK's synchronous connect retries forever when OpenD is not running, so
the factory first checks that the port answers, and every call has a timeout.
Calls run on one dedicated worker thread, so a hung SDK call can never use up
the threads other sources need; after a timeout the source cools down and
answers Unavailable at once until the cool-down ends.
"""

import asyncio
import logging
import socket
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from core.clock import Clock
from mcp_servers.data.models import Bar, Bars, QuoteSnapshot, Unavailable

logger = logging.getLogger(__name__)
_SOURCE = "moomoo"
# Mirrors moomoo.RET_OK / RET_ERROR so tests need neither OpenD nor the SDK.
RET_OK = 0
RET_ERROR = -1

_NEW_YORK = ZoneInfo("America/New_York")

type ContextFactory = Callable[[], Any]


def moomoo_console_to_stderr() -> None:
    """The SDK logs to stdout, which is the MCP stdio channel; move it."""
    for handler in logging.getLogger("FTConsoleLog").handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stderr)  # pyright: ignore[reportUnknownMemberType]


def default_context_factory(
    host: str, port: int, *, connect_timeout_s: float = 3.0
) -> ContextFactory:
    def create() -> Any:
        try:
            socket.create_connection((host, port), timeout=connect_timeout_s).close()
        except OSError as error:
            raise ConnectionError(
                f"OpenD is not reachable at {host}:{port}: {error}"
            ) from error
        from moomoo import OpenQuoteContext

        moomoo_console_to_stderr()

        return OpenQuoteContext(host=host, port=port)

    return create


def _decimal(value: Any) -> Decimal:
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"not a number: {value!r}") from error
    if not number.is_finite():
        raise ValueError(f"not a finite number: {value!r}")
    return number


class MoomooQuoteSource:
    def __init__(
        self,
        context_factory: ContextFactory,
        *,
        clock: Clock,
        call_timeout_s: float = 10.0,
        cool_down_s: float = 60.0,
    ) -> None:
        self._cool_down = timedelta(seconds=cool_down_s)
        self._factory = context_factory
        self._clock = clock
        self._call_timeout_s = call_timeout_s
        self._context: Any = None
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="moomoo")
        self._cool_until: datetime | None = None

    def _ctx(self) -> Any:
        # Only ever runs on the single worker thread, so no lock is needed.
        if self._context is None:
            self._context = self._factory()
        return self._context

    async def _call[T](self, what: str, work: Callable[[Any], T]) -> T | Unavailable:
        now = self._clock.now()
        if self._cool_until is not None and now < self._cool_until:
            return Unavailable(
                reason=f"{what} skipped: cooling down after a timeout", source=_SOURCE
            )
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout(self._call_timeout_s):
                return await loop.run_in_executor(
                    self._worker, lambda: work(self._ctx())
                )
        except TimeoutError:
            logger.warning("moomoo %s timed out", what)
            self._cool_until = now + self._cool_down
            return Unavailable(
                reason=f"{what} timed out after {self._call_timeout_s}s",
                source=_SOURCE,
            )
        except Exception as error:
            logger.warning("moomoo %s failed: %s", what, error)
            return Unavailable(reason=f"{what} failed: {error}", source=_SOURCE)

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        symbol = symbol.strip().upper()
        answer = await self._call(
            "snapshot", lambda ctx: ctx.get_market_snapshot([f"US.{symbol}"])
        )
        if isinstance(answer, Unavailable):
            return answer
        ret, data = answer
        if ret != RET_OK or len(data) == 0:
            return Unavailable(reason=f"snapshot refused: {data}", source=_SOURCE)
        row = data.iloc[0]
        try:
            price = _decimal(row["last_price"])
            previous = _decimal(row["prev_close_price"])
            volume = int(row["volume"])
        except (KeyError, TypeError, ValueError) as error:
            return Unavailable(reason=f"bad snapshot row: {error}", source=_SOURCE)
        return QuoteSnapshot(
            symbol=symbol,
            price_usd=price,
            change_pct=(price - previous) / previous if previous else None,
            volume=volume,
            as_of=self._clock.now(),
            source=_SOURCE,
        )

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        symbol = symbol.strip().upper()
        # Without start and end the SDK starts a year back and pages forward,
        # which would return old bars; ask for a window ending today instead.
        today = self._clock.now().astimezone(_NEW_YORK).date()
        start = today - timedelta(days=days * 7 // 5 + 14)
        answer = await self._call(
            "history kline",
            lambda ctx: ctx.request_history_kline(
                f"US.{symbol}",
                start=start.isoformat(),
                end=today.isoformat(),
                ktype="K_DAY",
                max_count=None,
            ),
        )
        if isinstance(answer, Unavailable):
            return answer
        ret, data, _ = answer
        if ret != RET_OK or len(data) == 0:
            return Unavailable(reason=f"history refused: {data}", source=_SOURCE)
        try:
            bars = tuple(
                Bar(
                    day=datetime.fromisoformat(str(row["time_key"])).date(),
                    open_usd=_decimal(row["open"]),
                    high_usd=_decimal(row["high"]),
                    low_usd=_decimal(row["low"]),
                    close_usd=_decimal(row["close"]),
                    volume=int(row["volume"]),
                )
                for _, row in data.tail(days).iterrows()
            )
        except (KeyError, TypeError, ValueError) as error:
            return Unavailable(reason=f"bad kline row: {error}", source=_SOURCE)
        return Bars(symbol=symbol, bars=bars, as_of=self._clock.now(), source=_SOURCE)

    async def close(self) -> None:
        if self._context is not None:
            context, self._context = self._context, None
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(self._worker, context.close)
        self._worker.shutdown(wait=False, cancel_futures=True)
