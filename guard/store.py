"""guard.db: the guard is its only writer."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Self

import aiosqlite

from core.sqlite import open_database

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


@dataclass(frozen=True)
class Lot:
    """A held position as the guard knows it; levels are fixed at entry."""

    symbol: str
    avg_cost_usd: Decimal
    first_seen: date
    atr_usd: Decimal | None
    stop_usd: Decimal | None
    take_usd: Decimal | None


def _dec(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


class GuardStore:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db

    @classmethod
    async def open(cls, path: Path) -> Self:
        return cls(await open_database(path, _MIGRATIONS_DIR))

    async def close(self) -> None:
        await self._db.close()

    async def lots(self) -> dict[str, Lot]:
        async with self._db.execute(
            "SELECT symbol, avg_cost_usd, first_seen, atr_usd, stop_usd, take_usd "
            "FROM lots"
        ) as cursor:
            rows = await cursor.fetchall()
        return {
            row[0]: Lot(
                symbol=row[0],
                avg_cost_usd=Decimal(row[1]),
                first_seen=date.fromisoformat(row[2]),
                atr_usd=_dec(row[3]),
                stop_usd=_dec(row[4]),
                take_usd=_dec(row[5]),
            )
            for row in rows
        }

    async def save_lot(self, lot: Lot) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO lots (symbol, avg_cost_usd, first_seen, atr_usd, "
            "stop_usd, take_usd) VALUES (?, ?, ?, ?, ?, ?)",
            (
                lot.symbol,
                str(lot.avg_cost_usd),
                lot.first_seen.isoformat(),
                _text(lot.atr_usd),
                _text(lot.stop_usd),
                _text(lot.take_usd),
            ),
        )
        await self._db.commit()

    async def drop_lot(self, symbol: str) -> None:
        await self._db.execute("DELETE FROM lots WHERE symbol = ?", (symbol,))
        await self._db.commit()

    async def raise_peak(self, equity_usd: Decimal) -> Decimal:
        """Remember the highest account value seen; returns it."""
        async with self._db.execute("SELECT equity_usd FROM account_peak") as cursor:
            row = await cursor.fetchone()
        peak_usd = equity_usd if row is None else max(Decimal(row[0]), equity_usd)
        if row is None or peak_usd > Decimal(row[0]):
            await self._db.execute(
                "INSERT OR REPLACE INTO account_peak (id, equity_usd) VALUES (1, ?)",
                (str(peak_usd),),
            )
            await self._db.commit()
        return peak_usd

    async def mark_notified(self, key: str) -> bool:
        """True the first time ``key`` is seen; pushes are sent only then."""
        cursor = await self._db.execute(
            "INSERT OR IGNORE INTO notified (notice_key) VALUES (?)", (key,)
        )
        await self._db.commit()
        return cursor.rowcount == 1
