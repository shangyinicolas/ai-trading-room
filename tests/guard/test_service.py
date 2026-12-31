from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from mcp.client import Client

from core.calendar import TradingCalendar
from core.clock import FixedClock
from core.domain import Rating, Side
from core.settings import load_example_settings
from guard.broker import BrokerOrder, McpGuardBroker, PlaceResult, RiskFlags
from guard.rules import Holding, SellAction
from guard.service import GatewaySessionLostError, Guard
from guard.settings import GuardSettings
from guard.store import GuardStore
from notify.models import Notice, NoticeKind
from tests.meeting.harness import CONFIG_DIR, meeting_harness

NOW = datetime(2026, 11, 18, 15, 0, tzinfo=UTC)
SETTINGS = load_example_settings(GuardSettings, "guard", CONFIG_DIR)
RETRY_ID = "guard:stop:NVDA:2026-11-18#2"


@dataclass
class FakeBroker:
    holdings_: list[Holding] = field(default_factory=list[Holding])
    flags: RiskFlags = field(default_factory=lambda: RiskFlags(False, False, False))
    orders_: list[BrokerOrder] = field(default_factory=list[BrokerOrder])
    atr_usd: Decimal | None = Decimal(5)
    down: bool = False
    reject: bool = False
    reject_code: str = "no_position_to_sell"
    reject_reason: str = "limit too far"
    sold: list[SellAction] = field(default_factory=list[SellAction])
    clock: FixedClock | None = None
    cancelled: list[str] = field(default_factory=list[str])
    log: list[str] = field(default_factory=list[str])
    equity_usd: Decimal = Decimal(1000)

    async def equity(self) -> Decimal:
        return self.equity_usd

    async def cancel(self, order_id: str) -> None:
        self.cancelled.append(order_id)
        self.log.append(f"cancel {order_id}")
        self.orders_ = [
            replace(o, status="cancelled") if o.order_id == order_id else o
            for o in self.orders_
        ]

    async def holdings(self) -> list[Holding]:
        if self.down:
            raise ConnectionError("gateway down")
        return list(self.holdings_)

    async def risk_flags(self) -> RiskFlags:
        if self.down:
            raise ConnectionError("gateway down")
        return self.flags

    async def orders(self) -> list[BrokerOrder]:
        if self.down:
            raise ConnectionError("gateway down")
        return list(self.orders_)

    async def atr(self, symbol: str) -> Decimal | None:
        return self.atr_usd

    async def plan_levels(self, symbol: str) -> tuple[Decimal, Decimal] | None:
        return None

    async def sell(self, action: SellAction) -> PlaceResult:
        self.sold.append(action)
        self.log.append(f"sell {action.decision_id}")
        order_id = f"o-{len(self.sold)}"
        status = "rejected" if self.reject else "submitted"
        reasons = (self.reject_reason,) if self.reject else ()
        codes = (self.reject_code,) if self.reject else ()
        self.orders_.append(
            BrokerOrder(
                order_id=order_id,
                decision_id=action.decision_id,
                symbol=action.symbol,
                side="sell",
                qty=action.qty,
                limit_usd=action.limit_usd,
                status=status,
                source="guard",
                reasons=reasons,
                created_at=self.clock.now() if self.clock else None,
                codes=codes,
            )
        )
        return PlaceResult(order_id, status, reasons, codes)


class Inbox:
    def __init__(self, fail: bool = False, log: list[str] | None = None) -> None:
        self.notices: list[Notice] = []
        self.fail = fail
        self.log = log if log is not None else []

    async def send(self, notice: Notice) -> bool:
        if self.fail:
            raise RuntimeError("push service down")
        self.notices.append(notice)
        self.log.append(f"push {notice.kind}")
        return True

    def kinds(self) -> list[NoticeKind]:
        return [n.kind for n in self.notices]


@dataclass
class Env:
    guard: Guard
    broker: FakeBroker
    inbox: Inbox
    clock: FixedClock
    store: GuardStore


@asynccontextmanager
async def _env(
    tmp_path: Path, broker: FakeBroker, inbox: Inbox | None = None
) -> AsyncIterator[Env]:
    store = await GuardStore.open(tmp_path / "guard.db")
    clock = FixedClock(NOW)
    inbox = inbox or Inbox()
    broker.clock = clock
    guard = Guard(
        settings=SETTINGS,
        broker=broker,
        store=store,
        notifier=inbox,
        calendar=TradingCalendar(),
        clock=clock,
        inverse={"SH"},
    )
    try:
        yield Env(guard, broker, inbox, clock, store)
    finally:
        await store.close()


def _nvda(price: str) -> Holding:
    return Holding(
        "NVDA", Decimal(2), Decimal(100), Decimal(price), Decimal(2) * Decimal(price)
    )


async def test_stop_triggers_one_guard_sell_and_notice(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()  # learns the entry: stop at 90
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
        await env.guard.tick()  # order still working: not sent again
    assert [(a.symbol, a.reason, a.qty) for a in broker.sold] == [
        ("NVDA", "stop", Decimal(2))
    ]
    assert NoticeKind.GUARD_ACTION in env.inbox.kinds()


async def test_rejected_sell_retried_after_a_minute_three_times_a_day(
    tmp_path: Path,
) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")], reject=True)
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
        await env.guard.tick()  # rejected seconds ago: not yet
        for minutes in (1, 2, 3, 4):
            env.clock.set(NOW + timedelta(minutes=minutes, seconds=1))
            await env.guard.tick()
        env.clock.set(NOW + timedelta(days=1))
        await env.guard.tick()
    assert [a.decision_id for a in broker.sold] == [
        "guard:stop:NVDA:2026-11-18",
        RETRY_ID,
        "guard:stop:NVDA:2026-11-18#3",
        "guard:stop:NVDA:2026-11-19",
    ]
    assert env.inbox.kinds().count(NoticeKind.REJECTED) == 4


async def test_fills_and_rejections_notified_once(tmp_path: Path) -> None:
    old = BrokerOrder(
        "o-old", "d-0", "AAPL", "buy", Decimal(1), Decimal(1), "filled", "execution", ()
    )
    broker = FakeBroker(orders_=[old])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()  # first run: history is not pushed
        broker.orders_ += [
            BrokerOrder(
                "o-1",
                "d-1",
                "NVDA",
                "buy",
                Decimal(2),
                Decimal(180),
                "filled",
                "execution",
                (),
            ),
            BrokerOrder(
                "o-2",
                "d-2",
                "MSFT",
                "buy",
                Decimal(1),
                Decimal(400),
                "rejected",
                "execution",
                ("cash after order 12.00 USD is below the floor",),
                codes=("cash_floor",),
            ),
        ]
        await env.guard.tick()
        await env.guard.tick()
    assert env.inbox.kinds() == [NoticeKind.FILL, NoticeKind.REJECTED]
    fill = env.inbox.notices[0]
    assert (fill.symbol, fill.side, fill.qty) == ("NVDA", "buy", Decimal(2))
    assert env.inbox.notices[1].detail == "cash_floor"  # code only


async def test_connection_lost_alert_after_threshold_then_restored(
    tmp_path: Path,
) -> None:
    broker = FakeBroker(down=True)
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        env.clock.set(NOW + timedelta(seconds=30))
        await env.guard.tick()
        assert env.inbox.kinds() == []
        env.clock.set(NOW + timedelta(seconds=61))
        await env.guard.tick()
        await env.guard.tick()
        broker.down = False
        await env.guard.tick()
        await env.guard.tick()
    assert env.inbox.kinds() == [
        NoticeKind.CONNECTION_LOST,
        NoticeKind.CONNECTION_RESTORED,
    ]


async def test_halt_and_stop_file_notified_once_per_day(tmp_path: Path) -> None:
    broker = FakeBroker()
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.flags = RiskFlags(
            daily_loss_halted=True, drawdown_halted=False, stop_file_present=True
        )
        await env.guard.tick()
        await env.guard.tick()
    assert sorted(env.inbox.kinds()) == sorted([NoticeKind.HALT, NoticeKind.STOP_FILE])


async def test_drawdown_flattens_without_atr(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")], atr_usd=None)
    async with _env(tmp_path, broker) as env:
        broker.flags = RiskFlags(False, True, False)
        await env.guard.tick()
    assert [a.reason for a in broker.sold] == ["drawdown"]


async def test_notifier_failure_does_not_stop_tick(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker, Inbox(fail=True)) as env:
        await env.guard.tick()
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
    assert len(broker.sold) == 1


async def test_ledger_drops_sold_out_positions(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        assert set(await env.store.lots()) == {"NVDA"}
        broker.holdings_ = []
        await env.guard.tick()
        assert await env.store.lots() == {}


async def test_mcp_guard_broker_sells_through_the_trading_server(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        seed = await h.trading.place_order(
            decision_id="seed",
            symbol="NVDA",
            side=Side.BUY,
            qty=Decimal(2),
            limit_price_usd=Decimal("181"),
            rating=Rating.BUY,
        )
        assert seed.status != "rejected", seed.reasons
        from mcp_servers.broker.server import (
            build_readonly_server,
            build_trading_server,
        )

        async with (
            Client(build_readonly_server(h.broker)) as readonly,
            Client(build_trading_server(h.broker)) as trading,
        ):
            broker = McpGuardBroker(readonly, trading)
            (holding,) = await broker.holdings()
            assert holding.price_usd is not None
            action = SellAction("NVDA", Decimal(1), holding.price_usd, "stop", RETRY_ID)
            result = await broker.sell(action)
            orders = await broker.orders()
            flags = await broker.risk_flags()
    assert result.status != "rejected", result.reasons
    assert any(o.decision_id == RETRY_ID and o.source == "guard" for o in orders)
    assert flags.drawdown_halted is False
    assert replace(holding, qty=Decimal(2)) == holding


def _working(order_id: str, decision_id: str, side: str = "sell") -> BrokerOrder:
    return BrokerOrder(
        order_id,
        decision_id,
        "NVDA",
        side,
        Decimal(1),
        Decimal(120),
        "submitted",
        "execution",
        (),
        NOW,
    )


async def test_stop_cancels_other_working_orders_first(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.orders_.append(_working("o-tp", "m-1:NVDA"))
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
    assert broker.log[:2] == ["cancel o-tp", "sell guard:stop:NVDA:2026-11-18"]
    assert broker.sold[0].qty == Decimal(2)


async def test_working_guard_sell_is_repriced_when_price_keeps_falling(
    tmp_path: Path,
) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
        env.clock.set(NOW + timedelta(seconds=30))
        broker.holdings_ = [_nvda("85")]
        await env.guard.tick()  # too soon to reprice
        env.clock.set(NOW + timedelta(seconds=61))
        await env.guard.tick()
        await env.guard.tick()
    assert [a.decision_id for a in broker.sold] == [
        "guard:stop:NVDA:2026-11-18",
        "guard:stop:NVDA:2026-11-18#2",
    ]
    assert broker.cancelled == ["o-1"]
    assert broker.sold[1].limit_usd < broker.sold[0].limit_usd


async def test_lasting_gateway_failure_ends_the_session(tmp_path: Path) -> None:
    broker = FakeBroker(down=True)
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        assert not env.guard.session_lost
        env.clock.set(NOW + timedelta(seconds=61))
        with pytest.raises(GatewaySessionLostError):
            await env.guard.run_forever()
        env.guard.connect(FakeBroker(holdings_=[_nvda("100")]))
        assert not env.guard.session_lost
        await env.guard.connection_failed()  # a failed reconnect keeps the alert state
    assert env.inbox.kinds() == [NoticeKind.CONNECTION_LOST]


async def test_sells_go_out_before_pushes(tmp_path: Path) -> None:
    log: list[str] = []
    broker = FakeBroker(holdings_=[_nvda("100"), replace(_nvda("100"), symbol="MSFT")])
    broker.log = log
    async with _env(tmp_path, broker, Inbox(log=log)) as env:
        await env.guard.tick()
        broker.flags = RiskFlags(False, True, False)
        await env.guard.tick()
    sells = [i for i, line in enumerate(log) if line.startswith("sell")]
    pushes = [i for i, line in enumerate(log) if line.startswith("push")]
    assert len(sells) == 2
    assert max(sells) < min(pushes)


async def test_unparsed_rejections_are_each_pushed(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")], reject=True)

    async def no_id(action: SellAction) -> PlaceResult:
        # Refused while parsing: the broker keeps no order record at all.
        broker.sold.append(action)
        return PlaceResult(None, "rejected", ("bad input",))

    broker.sell = no_id  # type: ignore[method-assign]
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.holdings_ = [_nvda("89")]
        await env.guard.tick()
        env.clock.set(NOW + timedelta(minutes=2))
        await env.guard.tick()
    assert env.inbox.kinds().count(NoticeKind.REJECTED) == 2


def test_importing_notify_quiets_request_logging() -> None:
    import logging

    import notify.channels  # noqa: F401

    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


# --- temporary refusals keep retrying; pushes carry codes -----------


async def _stop_ticks(env: Env, broker: FakeBroker, minutes: int) -> None:
    await env.guard.tick()  # learns the entry: stop at 90
    broker.holdings_ = [_nvda("89")]
    await env.guard.tick()
    for minute in range(1, minutes + 1):
        env.clock.set(NOW + timedelta(minutes=minute, seconds=1))
        await env.guard.tick()


async def test_temporary_rejections_do_not_use_up_attempts(tmp_path: Path) -> None:
    broker = FakeBroker(
        holdings_=[_nvda("100")], reject=True, reject_code="context_unavailable"
    )
    async with _env(tmp_path, broker) as env:
        await _stop_ticks(env, broker, 5)
    assert len(broker.sold) == 6


async def test_final_rejections_stop_after_max_attempts(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")], reject=True)
    async with _env(tmp_path, broker) as env:
        await _stop_ticks(env, broker, 5)
    assert len(broker.sold) == 3


async def test_repeated_temporary_rejection_pushes_once(tmp_path: Path) -> None:
    broker = FakeBroker(
        holdings_=[_nvda("100")], reject=True, reject_code="limit_deviation"
    )
    async with _env(tmp_path, broker) as env:
        await _stop_ticks(env, broker, 3)
    assert env.inbox.kinds().count(NoticeKind.REJECTED) == 1


async def test_guard_notice_has_codes_not_amounts(tmp_path: Path) -> None:
    broker = FakeBroker(
        holdings_=[_nvda("100")],
        reject=True,
        reject_reason="cash after order 1234.56 USD is below the floor 500.00 USD",
    )
    async with _env(tmp_path, broker) as env:
        await _stop_ticks(env, broker, 0)
    (notice,) = [n for n in env.inbox.notices if n.kind is NoticeKind.REJECTED]
    assert notice.detail == "no_position_to_sell"


async def test_each_round_reports_a_heartbeat(tmp_path: Path) -> None:
    beats: list[int] = []
    broker = FakeBroker(down=True)
    async with _env(tmp_path, broker) as env:
        env.guard._on_tick = lambda: beats.append(1)  # pyright: ignore[reportPrivateUsage]
        await env.guard.tick()
        env.clock.set(NOW + timedelta(seconds=61))
        with pytest.raises(GatewaySessionLostError):
            await env.guard.run_forever()
    assert beats == [1]


async def test_a_deep_account_drawdown_is_pushed_once_a_day(tmp_path: Path) -> None:
    broker = FakeBroker(holdings_=[_nvda("100")])
    async with _env(tmp_path, broker) as env:
        await env.guard.tick()
        broker.equity_usd = Decimal(810)
        await env.guard.tick()
        assert env.inbox.notices == []
        broker.equity_usd = Decimal(800)
        await env.guard.tick()
        await env.guard.tick()
        (notice,) = env.inbox.notices
        assert notice.kind is NoticeKind.HALT
        assert "800" not in f"{notice.title} {notice.detail}"
        assert broker.sold == []
