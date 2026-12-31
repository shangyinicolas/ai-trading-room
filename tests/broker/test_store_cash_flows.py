from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import aiosqlite
import pytest

from mcp_servers.broker.adapter import CashFlow
from mcp_servers.broker.state import initial_state
from mcp_servers.broker.store import JumpUpdate, TradingStore

NOW = datetime(2026, 12, 18, 15, 0, tzinfo=UTC)
DAY = date(2026, 12, 18)
FLOW = CashFlow("moomoo:1", DAY, Decimal("640"), "Deposit")


async def test_flow_and_state_are_saved_together_and_survive_reopen(
    tmp_path: Path,
) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    state = initial_state(DAY, Decimal("1640"))
    await store.save_cash_flow_with_state(FLOW, state, NOW, jumps=JumpUpdate())
    await store.close()
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        assert await store.has_cash_flow("moomoo:1")
        assert not await store.has_cash_flow("moomoo:2")
        assert await store.load_risk_state() == state
    finally:
        await store.close()


async def test_a_flow_cannot_be_recorded_twice(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    state = initial_state(DAY, Decimal("1640"))
    try:
        await store.save_cash_flow_with_state(FLOW, state, NOW, jumps=JumpUpdate())
        with pytest.raises(aiosqlite.IntegrityError):
            await store.save_cash_flow_with_state(FLOW, state, NOW, jumps=JumpUpdate())
    finally:
        await store.close()


async def test_sync_day_and_account_basis_round_trip(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        assert await store.last_cash_flow_day() is None
        assert await store.account_basis() is None
        await store.save_cash_flow_day(DAY)
        await store.save_account_basis("whole_account")
        assert await store.last_cash_flow_day() == DAY
        assert await store.account_basis() == "whole_account"
    finally:
        await store.close()


async def test_equity_jumps_are_kept_newest_first_and_pruned(tmp_path: Path) -> None:
    store = await TradingStore.open(tmp_path / "t.db")
    try:
        old_day = date(2026, 12, 1)
        await store.add_equity_jump(
            old_day, Decimal(1), Decimal(2), Decimal(1), keep_from=old_day
        )
        await store.add_equity_jump(
            DAY, Decimal(100), Decimal(110), Decimal(105), keep_from=DAY
        )
        (jump,) = await store.equity_jumps()
        assert (jump.before_usd, jump.max_after_usd) == (Decimal(100), Decimal(110))
        await store.raise_jump_maxima([jump.jump_id], Decimal(120))
        (raised,) = await store.equity_jumps()
        assert raised.max_after_usd == Decimal(120)
        await store.save_cash_flow_with_state(
            None,
            initial_state(DAY, Decimal(110)),
            NOW,
            jumps=JumpUpdate(shift_usd=Decimal(5)),
        )
        (shifted,) = await store.equity_jumps()
        assert (shifted.peak_before_usd, shifted.max_after_usd) == (
            Decimal(110),
            Decimal(125),
        )
        await store.save_risk_state(initial_state(DAY, Decimal(110)), clear_jumps=True)
        assert await store.equity_jumps() == []
    finally:
        await store.close()
