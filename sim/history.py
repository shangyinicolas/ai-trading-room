"""Historical daily bars replayed through a simulated day.

A day has five moments: before the open the quote is the previous close;
during the session the price walks open, low, high, close on an up day and
open, high, low, close on a down day. Bars only ever include days that have
closed before the current one, so a meeting can never see the future.
"""

import json
import random
from collections.abc import Iterable, Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from core.calendar import TradingCalendar
from core.clock import NEW_YORK
from mcp_servers.data.models import Bar, Bars, QuoteSnapshot, Unavailable

type Phase = Literal["premarket", "open", "mid1", "mid2", "close"]

PHASE_TIMES: dict[Phase, time] = {
    "premarket": time(8, 30),
    "open": time(9, 31),
    "mid1": time(11, 0),
    "mid2": time(13, 30),
    "close": time(15, 55),
}
_SOURCE = "yfinance"
_CENT = Decimal("0.01")


class History:
    def __init__(self, bars: dict[str, list[Bar]]) -> None:
        self._bars = {s: sorted(b, key=lambda bar: bar.day) for s, b in bars.items()}
        self._index = {
            s: {bar.day: i for i, bar in enumerate(b)} for s, b in self._bars.items()
        }
        self._day: date | None = None
        self._phase: Phase = "premarket"

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(self._bars)

    def trading_days(self) -> list[date]:
        """Days every symbol has a bar for, oldest first."""
        sets = [set(index) for index in self._index.values()]
        return sorted(set.intersection(*sets)) if sets else []

    def set_moment(self, day: date, phase: Phase) -> None:
        self._day = day
        self._phase = phase

    @property
    def day(self) -> date:
        assert self._day is not None, "set_moment first"
        return self._day

    @property
    def phase(self) -> Phase:
        return self._phase

    def now(self) -> datetime:
        return datetime.combine(self.day, PHASE_TIMES[self._phase], tzinfo=NEW_YORK)

    def _today(self, symbol: str) -> tuple[Bar | None, Bar | None]:
        """(today's bar, the previous bar) for the current day."""
        bars = self._bars.get(symbol)
        if not bars:
            return None, None
        index = self._index[symbol].get(self.day)
        if index is None:
            earlier = [b for b in bars if b.day < self.day]
            return None, earlier[-1] if earlier else None
        return bars[index], bars[index - 1] if index > 0 else None

    def price(self, symbol: str) -> Decimal | None:
        today, previous = self._today(symbol)
        if self._phase == "premarket" or today is None:
            return None if previous is None else previous.close_usd
        up = today.close_usd >= today.open_usd
        path = {
            "open": today.open_usd,
            "mid1": today.low_usd if up else today.high_usd,
            "mid2": today.high_usd if up else today.low_usd,
            "close": today.close_usd,
        }
        return path[self._phase]

    def close(self, symbol: str, day: date) -> Decimal | None:
        index = self._index.get(symbol, {}).get(day)
        return None if index is None else self._bars[symbol][index].close_usd

    def previous_close(self, symbol: str) -> Decimal | None:
        _, previous = self._today(symbol)
        return None if previous is None else previous.close_usd

    async def quote(self, symbol: str) -> QuoteSnapshot | Unavailable:
        price = self.price(symbol)
        if price is None:
            return Unavailable(reason=f"no history for {symbol}", source=_SOURCE)
        previous = self.previous_close(symbol)
        change = (
            Decimal(0)
            if self._phase == "premarket" or not previous
            else price / previous - 1
        )
        return QuoteSnapshot(
            symbol=symbol,
            price_usd=price,
            change_pct=change,
            volume=None,
            as_of=self.now(),
            source=_SOURCE,
        )

    def closed_bars(self, symbol: str) -> list[Bar]:
        """Every bar of a day that ended before the current day."""
        return [b for b in self._bars.get(symbol, []) if b.day < self.day]

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        closed = self.closed_bars(symbol)
        if not closed:
            return Unavailable(reason=f"no history for {symbol}", source=_SOURCE)
        return Bars(
            symbol=symbol,
            bars=tuple(closed[-days:]),
            as_of=self.now(),
            source=_SOURCE,
        )


def _sessions(start: date, count: int) -> list[date]:
    calendar = TradingCalendar()
    days: list[date] = []
    day = start
    while len(days) < count:
        if calendar.is_trading_day(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def synthetic_history(
    symbols: Iterable[str], start: date, days: int, seed: int
) -> History:
    """Deterministic random walks with a per-symbol drift, for offline tests."""
    sessions = _sessions(start, days)
    bars: dict[str, list[Bar]] = {}
    for position, symbol in enumerate(symbols):
        rng = random.Random(f"{seed}:{symbol}")
        drift = (position % 5 - 2) * 0.002
        price = 50 + rng.random() * 150
        series: list[Bar] = []
        for day in sessions:
            open_price = price * (1 + rng.gauss(0, 0.004))
            close_price = open_price * (1 + drift + rng.gauss(0, 0.015))
            high = max(open_price, close_price) * (1 + abs(rng.gauss(0, 0.006)))
            low = min(open_price, close_price) * (1 - abs(rng.gauss(0, 0.006)))
            series.append(
                Bar(
                    day=day,
                    open_usd=_money(open_price),
                    high_usd=_money(high),
                    low_usd=_money(low),
                    close_usd=_money(close_price),
                    volume=rng.randint(1_000_000, 5_000_000),
                )
            )
            price = close_price
        bars[symbol] = series
    return History(bars)


def _money(value: float) -> Decimal:
    return Decimal(str(value)).quantize(_CENT)


def download_history(
    symbols: Sequence[str], start: date, end: date, cache: Path
) -> History:
    """Real daily bars from yfinance, cached as JSON so later runs are offline."""
    if cache.is_file():
        return _load(cache)
    import yfinance as yf  # pyright: ignore[reportMissingTypeStubs]

    frame: Any = yf.download(  # pyright: ignore[reportUnknownMemberType]
        list(symbols),
        start=start.isoformat(),
        end=(end + timedelta(days=1)).isoformat(),
        interval="1d",
        auto_adjust=False,
        group_by="ticker",
        progress=False,
        threads=True,
    )
    raw: dict[str, list[dict[str, str | int]]] = {}
    for symbol in symbols:
        try:
            table: Any = frame[symbol].dropna()
        except KeyError:
            continue
        rows: list[dict[str, str | int]] = [
            {
                "day": stamp.date().isoformat(),
                "open": str(_money(float(row["Open"]))),
                "high": str(_money(float(row["High"]))),
                "low": str(_money(float(row["Low"]))),
                "close": str(_money(float(row["Close"]))),
                "volume": int(row["Volume"]),
            }
            for stamp, row in table.iterrows()
        ]
        if rows:
            raw[symbol] = rows
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(raw), encoding="utf-8")
    return _load(cache)


def _load(cache: Path) -> History:
    raw: dict[str, list[dict[str, str | int]]] = json.loads(
        cache.read_text(encoding="utf-8")
    )
    return History(
        {
            symbol: [
                Bar(
                    day=date.fromisoformat(str(row["day"])),
                    open_usd=Decimal(str(row["open"])),
                    high_usd=Decimal(str(row["high"])),
                    low_usd=Decimal(str(row["low"])),
                    close_usd=Decimal(str(row["close"])),
                    volume=int(row["volume"]),
                )
                for row in rows
            ]
            for symbol, rows in raw.items()
        }
    )
