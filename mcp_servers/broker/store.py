"""trading.db access; the broker gateway is its only writer."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Self

import aiosqlite

from core.clock import require_aware
from core.domain import (
    AccountSnapshot,
    Fill,
    OrderSource,
    OrderStatus,
    Rating,
    Side,
)
from core.sqlite import open_database
from mcp_servers.broker.adapter import CashFlow
from mcp_servers.broker.risk import OrderIntent, RejectCode, Rejection, RiskDecision
from mcp_servers.broker.state import RiskState

_MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_SELECT_ORDERS = (
    "SELECT order_id, decision_id, symbol, side, qty, limit_price_usd, rating, "
    "source, status, rejections_json, created_at_utc, updated_at_utc FROM orders"
)
_INSERT_ORDER = (
    "INSERT INTO orders (order_id, decision_id, symbol, side, qty, limit_price_usd, "
    "rating, source, status, rejections_json, created_at_utc, updated_at_utc) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


@dataclass(frozen=True)
class OrderRecord:
    order_id: str
    decision_id: str
    symbol: str
    side: Side
    qty: Decimal
    limit_price_usd: Decimal
    rating: Rating
    source: OrderSource
    status: OrderStatus
    rejections: tuple[Rejection, ...]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Trade:
    """One fill with its order's symbol and side, for the virtual ledger."""

    symbol: str
    side: Side
    qty: Decimal
    price_usd: Decimal
    filled_at: datetime
    order_id: str = ""


@dataclass(frozen=True)
class EquityJump:
    """Equity moved from ``before_usd`` to ``after_usd`` between two observations
    on ``day`` (New York date); ``max_after_usd`` is the highest seen since."""

    jump_id: int
    day: date
    before_usd: Decimal
    after_usd: Decimal
    peak_before_usd: Decimal
    max_after_usd: Decimal


@dataclass(frozen=True)
class JumpUpdate:
    """How recording one flow changes the kept equity jumps.

    A flow recorded as it shows up comes after every kept jump, so each jump's
    peak-before and highest equity move by it (``shift_usd``). A flow restored
    from jump ``used_jump_id`` removes that jump and lifts the peak-before of
    each later jump to at least that jump's peak-before plus the flow
    (``later_peak_floor_usd``), which it would have been had the flow been
    recorded at the jump.
    """

    shift_usd: Decimal = Decimal(0)
    used_jump_id: int | None = None
    later_peak_floor_usd: Decimal | None = None


def _utc_text(moment: datetime) -> str:
    return require_aware(moment).astimezone(UTC).isoformat()


def _parse_utc(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def _rejections_json(rejections: Sequence[Rejection]) -> str:
    return json.dumps(
        [{"code": r.code.value, "message": r.message} for r in rejections]
    )


def _parse_rejections(text: str) -> tuple[Rejection, ...]:
    items: list[dict[str, str]] = json.loads(text)
    return tuple(Rejection(RejectCode(i["code"]), i["message"]) for i in items)


def _order_from_row(row: aiosqlite.Row) -> OrderRecord:
    return OrderRecord(
        order_id=row[0],
        decision_id=row[1],
        symbol=row[2],
        side=Side(row[3]),
        qty=Decimal(row[4]),
        limit_price_usd=Decimal(row[5]),
        rating=Rating(row[6]),
        source=OrderSource(row[7]),
        status=OrderStatus(row[8]),
        rejections=_parse_rejections(row[9]),
        created_at=_parse_utc(row[10]),
        updated_at=_parse_utc(row[11]),
    )


class TradingStore:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db

    @classmethod
    async def open(cls, path: Path) -> Self:
        """Open (creating if needed) the database and apply pending migrations."""
        return cls(await open_database(path, _MIGRATIONS_DIR))

    async def close(self) -> None:
        await self._db.close()

    # --- operator requests ---------------------------------------------

    async def add_operator_request(
        self, kind: str, amount_usd: Decimal | None, at: datetime
    ) -> None:
        await self._db.execute(
            "INSERT INTO operator_requests (kind, amount_usd, requested_at_utc) "
            "VALUES (?, ?, ?)",
            (kind, None if amount_usd is None else str(amount_usd), _utc_text(at)),
        )
        await self._db.commit()

    async def pending_operator_requests(
        self,
    ) -> list[tuple[int, str, Decimal | None]]:
        """(id, kind, amount) of requests not yet applied, oldest first."""
        async with self._db.execute(
            "SELECT id, kind, amount_usd FROM operator_requests "
            "WHERE applied_at_utc IS NULL ORDER BY id"
        ) as cur:
            rows = await cur.fetchall()
        return [
            (int(row[0]), str(row[1]), None if row[2] is None else Decimal(row[2]))
            for row in rows
        ]

    async def mark_operator_request_applied(
        self, request_id: int, at: datetime
    ) -> None:
        await self._db.execute(
            "UPDATE operator_requests SET applied_at_utc = ? WHERE id = ?",
            (_utc_text(at), request_id),
        )
        await self._db.commit()

    async def last_virtual_capital(self) -> Decimal | None:
        async with self._db.execute(
            "SELECT amount_usd FROM virtual_capital WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else Decimal(row[0])

    async def save_virtual_capital(self, amount_usd: Decimal) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO virtual_capital (id, amount_usd) VALUES (1, ?)",
            (str(amount_usd),),
        )
        await self._db.commit()

    # --- risk state ---------------------------------------------------------------

    async def load_risk_state(self) -> RiskState | None:
        async with self._db.execute(
            "SELECT trading_date, day_baseline_equity_usd, peak_equity_usd, "
            "opening_orders_today, is_daily_loss_halted, is_drawdown_halted, "
            "last_equity_usd FROM risk_state WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return RiskState(
            trading_date=date.fromisoformat(row[0]),
            day_baseline_equity_usd=Decimal(row[1]),
            peak_equity_usd=Decimal(row[2]),
            last_equity_usd=Decimal(row[6]),
            opening_orders_today=row[3],
            is_daily_loss_halted=bool(row[4]),
            is_drawdown_halted=bool(row[5]),
        )

    async def save_risk_state(
        self, state: RiskState, *, clear_jumps: bool = False
    ) -> None:
        """With ``clear_jumps`` the kept equity jumps go in the same commit."""
        await self._write_risk_state(state)
        if clear_jumps:
            await self._db.execute("DELETE FROM equity_jumps")
        await self._db.commit()

    async def _write_risk_state(self, state: RiskState) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO risk_state (id, trading_date, "
            "day_baseline_equity_usd, peak_equity_usd, opening_orders_today, "
            "is_daily_loss_halted, is_drawdown_halted, last_equity_usd) "
            "VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
            (
                state.trading_date.isoformat(),
                str(state.day_baseline_equity_usd),
                str(state.peak_equity_usd),
                state.opening_orders_today,
                int(state.is_daily_loss_halted),
                int(state.is_drawdown_halted),
                str(state.last_equity_usd),
            ),
        )

    # --- reported cash flows --------------------------------------------------------

    async def has_cash_flow(self, flow_id: str) -> bool:
        async with self._db.execute(
            "SELECT 1 FROM cash_flows WHERE flow_id = ?", (flow_id,)
        ) as cur:
            return await cur.fetchone() is not None

    async def save_cash_flow_with_state(
        self,
        flow: CashFlow | None,
        state: RiskState,
        at: datetime,
        *,
        jumps: JumpUpdate,
    ) -> None:
        """A flow (None for one from the operator, which has no broker id), the
        risk state it moved and the jump bookkeeping, in one transaction, so a
        crash can neither record it twice nor shift the breakers without a
        record."""
        try:
            if flow is not None:
                await self._db.execute(
                    "INSERT INTO cash_flows (flow_id, day, amount_usd, kind, "
                    "recorded_at_utc) VALUES (?, ?, ?, ?, ?)",
                    (
                        flow.flow_id,
                        flow.day.isoformat(),
                        str(flow.amount_usd),
                        flow.kind,
                        _utc_text(at),
                    ),
                )
            await self._write_risk_state(state)
            await self._update_jumps(jumps)
        except BaseException:
            await self._db.rollback()
            raise
        await self._db.commit()

    async def _update_jumps(self, update: JumpUpdate) -> None:
        if update.used_jump_id is not None:
            await self._db.execute(
                "DELETE FROM equity_jumps WHERE id = ?", (update.used_jump_id,)
            )
        for jump in await self.equity_jumps():
            peak_before = jump.peak_before_usd + update.shift_usd
            max_after = jump.max_after_usd + update.shift_usd
            if (
                update.used_jump_id is not None
                and update.later_peak_floor_usd is not None
                and jump.jump_id > update.used_jump_id
            ):
                peak_before = max(peak_before, update.later_peak_floor_usd)
            if (peak_before, max_after) != (jump.peak_before_usd, jump.max_after_usd):
                await self._db.execute(
                    "UPDATE equity_jumps SET peak_before_usd = ?, "
                    "max_after_usd = ? WHERE id = ?",
                    (str(peak_before), str(max_after), jump.jump_id),
                )

    async def add_equity_jump(
        self,
        day: date,
        before_usd: Decimal,
        after_usd: Decimal,
        peak_before_usd: Decimal,
        keep_from: date,
    ) -> None:
        """Record a jump and drop jumps from before ``keep_from``."""
        await self._db.execute(
            "DELETE FROM equity_jumps WHERE day < ?", (keep_from.isoformat(),)
        )
        await self._db.execute(
            "INSERT INTO equity_jumps (day, before_usd, after_usd, "
            "peak_before_usd, max_after_usd) VALUES (?, ?, ?, ?, ?)",
            (
                day.isoformat(),
                str(before_usd),
                str(after_usd),
                str(peak_before_usd),
                str(after_usd),
            ),
        )
        await self._db.commit()

    async def equity_jumps(self) -> list[EquityJump]:
        """Newest first."""
        async with self._db.execute(
            "SELECT id, day, before_usd, after_usd, peak_before_usd, max_after_usd "
            "FROM equity_jumps ORDER BY id DESC"
        ) as cur:
            rows = await cur.fetchall()
        return [
            EquityJump(
                jump_id=int(row[0]),
                day=date.fromisoformat(row[1]),
                before_usd=Decimal(row[2]),
                after_usd=Decimal(row[3]),
                peak_before_usd=Decimal(row[4]),
                max_after_usd=Decimal(row[5]),
            )
            for row in rows
        ]

    async def raise_jump_maxima(
        self, jump_ids: Sequence[int], equity_usd: Decimal
    ) -> None:
        for jump_id in jump_ids:
            await self._db.execute(
                "UPDATE equity_jumps SET max_after_usd = ? WHERE id = ?",
                (str(equity_usd), jump_id),
            )
        await self._db.commit()

    async def last_cash_flow_day(self) -> date | None:
        async with self._db.execute(
            "SELECT last_day FROM cash_flow_sync WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else date.fromisoformat(row[0])

    async def save_cash_flow_day(self, day: date) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO cash_flow_sync (id, last_day) VALUES (1, ?)",
            (day.isoformat(),),
        )
        await self._db.commit()

    async def account_basis(self) -> str | None:
        """'ledger' or 'whole_account' as of the last start; None before any."""
        async with self._db.execute(
            "SELECT basis FROM account_basis WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else str(row[0])

    async def save_account_basis(self, basis: str) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO account_basis (id, basis) VALUES (1, ?)",
            (basis,),
        )
        await self._db.commit()

    async def broker_account(self) -> str | None:
        """The account this database was last used with; None before any."""
        async with self._db.execute(
            "SELECT account FROM broker_account WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else str(row[0])

    async def save_broker_account(self, account: str) -> None:
        await self._db.execute(
            "INSERT OR REPLACE INTO broker_account (id, account) VALUES (1, ?)",
            (account,),
        )
        await self._db.commit()

    # --- orders ---------------------------------------------------------------------

    async def insert_order(self, record: OrderRecord) -> None:
        await self._db.execute(
            _INSERT_ORDER,
            (
                record.order_id,
                record.decision_id,
                record.symbol,
                record.side.value,
                str(record.qty),
                str(record.limit_price_usd),
                record.rating.value,
                record.source.value,
                record.status.value,
                _rejections_json(record.rejections),
                _utc_text(record.created_at),
                _utc_text(record.updated_at),
            ),
        )
        await self._db.execute(
            "INSERT INTO order_status_history (order_id, status, at_utc) "
            "VALUES (?, ?, ?)",
            (record.order_id, record.status.value, _utc_text(record.created_at)),
        )
        await self._db.commit()

    async def update_order_status(
        self,
        order_id: str,
        status: OrderStatus,
        at: datetime,
        raw: Mapping[str, str],
    ) -> None:
        raw_json = json.dumps(dict(raw), sort_keys=True)
        await self._db.execute(
            "UPDATE orders SET status = ?, updated_at_utc = ?, broker_raw_json = ? "
            "WHERE order_id = ?",
            (status.value, _utc_text(at), raw_json, order_id),
        )
        await self._db.execute(
            "INSERT INTO order_status_history (order_id, status, at_utc, "
            "broker_raw_json) VALUES (?, ?, ?, ?)",
            (order_id, status.value, _utc_text(at), raw_json),
        )
        await self._db.commit()

    async def get_order(self, order_id: str) -> OrderRecord | None:
        async with self._db.execute(
            _SELECT_ORDERS + " WHERE order_id = ?", (order_id,)
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else _order_from_row(row)

    async def find_active_order_by_decision(
        self, decision_id: str
    ) -> OrderRecord | None:
        async with self._db.execute(
            _SELECT_ORDERS + " WHERE decision_id = ? ORDER BY rowid DESC",
            (decision_id,),
        ) as cur:
            rows = await cur.fetchall()
        for row in rows:
            record = _order_from_row(row)
            if record.status.is_active:
                return record
        return None

    async def list_orders(self, status: OrderStatus | None = None) -> list[OrderRecord]:
        if status is None:
            query = _SELECT_ORDERS + " ORDER BY rowid"
            params: tuple[str, ...] = ()
        else:
            query = _SELECT_ORDERS + " WHERE status = ? ORDER BY rowid"
            params = (status.value,)
        async with self._db.execute(query, params) as cur:
            rows = await cur.fetchall()
        return [_order_from_row(row) for row in rows]

    async def status_history(self, order_id: str) -> list[tuple[OrderStatus, datetime]]:
        async with self._db.execute(
            "SELECT status, at_utc FROM order_status_history WHERE order_id = ? "
            "ORDER BY id",
            (order_id,),
        ) as cur:
            rows = await cur.fetchall()
        return [(OrderStatus(row[0]), _parse_utc(row[1])) for row in rows]

    # --- fills ------------------------------------------------------------------------

    async def insert_fills(self, fills: Sequence[Fill]) -> None:
        """Insert fills, ignoring ones already stored (polling repeats them)."""
        await self._db.executemany(
            "INSERT OR IGNORE INTO fills (fill_id, order_id, qty, price_usd, "
            "filled_at_utc) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    f.fill_id,
                    f.order_id,
                    str(f.qty),
                    str(f.price_usd),
                    _utc_text(f.filled_at),
                )
                for f in fills
            ],
        )
        await self._db.commit()

    async def list_fills(self, order_id: str) -> list[Fill]:
        async with self._db.execute(
            "SELECT fill_id, order_id, qty, price_usd, filled_at_utc FROM fills "
            "WHERE order_id = ? ORDER BY rowid",
            (order_id,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            Fill(
                fill_id=row[0],
                order_id=row[1],
                qty=Decimal(row[2]),
                price_usd=Decimal(row[3]),
                filled_at=_parse_utc(row[4]),
            )
            for row in rows
        ]

    async def list_trades(self) -> list[Trade]:
        """Every fill of the system's own orders, oldest first."""
        async with self._db.execute(
            "SELECT o.symbol, o.side, f.qty, f.price_usd, f.filled_at_utc, "
            "f.order_id FROM fills f JOIN orders o ON o.order_id = f.order_id "
            "ORDER BY f.filled_at_utc, f.rowid"
        ) as cur:
            rows = await cur.fetchall()
        return [
            Trade(
                symbol=row[0],
                side=Side(row[1]),
                qty=Decimal(row[2]),
                price_usd=Decimal(row[3]),
                filled_at=_parse_utc(row[4]),
                order_id=row[5],
            )
            for row in rows
        ]

    # --- broker order references ------------------------------------------------------

    async def save_broker_ref(self, order_id: str, broker_order_id: str) -> None:
        """Remember the broker's id for our order, so polls survive a restart."""
        await self._db.execute(
            "INSERT OR REPLACE INTO broker_refs (order_id, broker_order_id) "
            "VALUES (?, ?)",
            (order_id, broker_order_id),
        )
        await self._db.commit()

    async def owner_of_broker_order(self, broker_order_id: str) -> str | None:
        """Our order id for a broker order id, if we already matched one."""
        async with self._db.execute(
            "SELECT order_id FROM broker_refs WHERE broker_order_id = ?",
            (broker_order_id,),
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else str(row[0])

    async def broker_ref(self, order_id: str) -> str | None:
        async with self._db.execute(
            "SELECT broker_order_id FROM broker_refs WHERE order_id = ?", (order_id,)
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else str(row[0])

    # --- risk events, cooldowns, snapshots --------------------------------------------

    async def insert_risk_event(
        self, at: datetime, intent: OrderIntent, decision: RiskDecision
    ) -> None:
        await self._db.execute(
            "INSERT INTO risk_events (at_utc, decision_id, symbol, side, qty, "
            "limit_price_usd, source, is_approved, rejections_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                _utc_text(at),
                intent.decision_id,
                intent.symbol,
                intent.side.value,
                str(intent.qty),
                str(intent.limit_price_usd),
                intent.source.value,
                int(decision.is_approved),
                _rejections_json(decision.rejections),
            ),
        )
        await self._db.commit()

    async def record_stop_out(self, symbol: str, day: date) -> None:
        await self._db.execute(
            "INSERT INTO cooldowns (symbol, stopped_out_on) VALUES (?, ?)",
            (symbol, day.isoformat()),
        )
        await self._db.commit()

    async def last_stop_out(self, symbol: str) -> date | None:
        async with self._db.execute(
            "SELECT MAX(stopped_out_on) FROM cooldowns WHERE symbol = ?", (symbol,)
        ) as cur:
            row = await cur.fetchone()
        if row is None or row[0] is None:
            return None
        return date.fromisoformat(row[0])

    async def insert_account_snapshot(
        self,
        at: datetime,
        account: AccountSnapshot,
        equity_usd: Decimal,
        cash_flow_usd: Decimal,
    ) -> None:
        positions = [
            {"symbol": p.symbol, "qty": str(p.qty), "avg_cost_usd": str(p.avg_cost_usd)}
            for p in account.positions
        ]
        await self._db.execute(
            "INSERT INTO account_snapshots (at_utc, cash_usd, equity_usd, "
            "positions_json, cash_flow_usd) VALUES (?, ?, ?, ?, ?)",
            (
                _utc_text(at),
                str(account.cash_usd),
                str(equity_usd),
                json.dumps(positions),
                str(cash_flow_usd),
            ),
        )
        await self._db.commit()
