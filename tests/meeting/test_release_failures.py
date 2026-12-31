"""A failed pre-market send is recorded, never lost or sent twice."""

from decimal import Decimal
from pathlib import Path
from typing import Any

from core.domain import Rating, Side
from meeting.broker_gateway import BrokerGatewayError, McpBrokerGateway, OrderOutcome
from meeting.events import EventType
from meeting.graph import release_queued_orders, resolve_stuck_sends
from meeting.store import QueuedOrderStatus
from tests.meeting.harness import (
    BEFORE_OPEN,
    Harness,
    buy,
    fake_llm,
    meeting_harness,
    of_type,
)
from tests.meeting.test_reprice import OPEN


class Flaky:
    """The real gateway, with chosen calls failing."""

    def __init__(
        self,
        real: McpBrokerGateway,
        *,
        fail_symbols: set[str],
        reach_broker: bool = False,
        lookup_fails: bool = False,
    ) -> None:
        self.real = real
        self.fail_symbols = fail_symbols
        self.reach_broker = reach_broker
        self.lookup_fails = lookup_fails
        self.placed: list[str] = []

    async def get_account(self) -> Any:
        return await self.real.get_account()

    async def get_quote(self, symbol: str) -> Decimal | None:
        return await self.real.get_quote(symbol)

    async def get_orders(self) -> list[dict[str, Any]]:
        if self.lookup_fails:
            raise BrokerGatewayError("get_orders failed: timed out")
        return await self.real.get_orders()

    async def place_order(
        self,
        *,
        decision_id: str,
        symbol: str,
        side: Side,
        qty: Decimal,
        limit_price_usd: Decimal,
        rating: Rating,
    ) -> OrderOutcome:
        self.placed.append(symbol)
        if symbol in self.fail_symbols:
            if self.reach_broker:
                await self.real.place_order(
                    decision_id=decision_id,
                    symbol=symbol,
                    side=side,
                    qty=qty,
                    limit_price_usd=limit_price_usd,
                    rating=rating,
                )
            raise BrokerGatewayError("place_order failed: timed out")
        return await self.real.place_order(
            decision_id=decision_id,
            symbol=symbol,
            side=side,
            qty=qty,
            limit_price_usd=limit_price_usd,
            rating=rating,
        )


async def _queue_two(h: Harness) -> None:
    h.clock.set(BEFORE_OPEN)
    llm = fake_llm(
        trader=[buy("NVDA", "0.05"), buy("MSFT", "0.05")],
        portfolio_manager=[buy("NVDA", "0.05"), buy("MSFT", "0.05")],
    )
    await h.run(h.context("m-1", "premarket", llm), ["NVDA", "MSFT"])
    assert len(await h.store.queued_orders("m-1")) == 2
    h.clock.set(OPEN)


async def _statuses(h: Harness) -> dict[str, QueuedOrderStatus]:
    return {q.symbol: q.status for q in await h.store.queued_orders("m-1")}


def _released(events: list[Any], symbol: str) -> dict[str, Any]:
    found = [
        e.content for e in of_type(events, EventType.ORDER_STATUS) if e.symbol == symbol
    ]
    return found[-1]


async def test_send_error_marks_order_and_continues(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        flaky = Flaky(h.trading, fail_symbols={"NVDA"})
        outcomes = await release_queued_orders(h.store, h.events, flaky, "m-1")
        statuses = await _statuses(h)
        events = await h.store.events("m-1")
    assert statuses == {
        "NVDA": QueuedOrderStatus.FAILED,
        "MSFT": QueuedOrderStatus.SENT,
    }
    assert _released(events, "NVDA")["status"] == "failed"
    assert sorted(o.status for o in outcomes) == ["failed", "filled"]


async def test_send_error_found_at_broker_is_sent(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        flaky = Flaky(h.trading, fail_symbols={"NVDA"}, reach_broker=True)
        await release_queued_orders(h.store, h.events, flaky, "m-1")
        statuses = await _statuses(h)
        events = await h.store.events("m-1")
        orders = await h.broker.list_orders()
    assert statuses["NVDA"] is QueuedOrderStatus.SENT
    nvda = next(o for o in orders if o.symbol == "NVDA")
    assert _released(events, "NVDA")["order_id"] == nvda.order_id


async def test_send_error_and_lookup_error_stays_uncertain(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        flaky = Flaky(h.trading, fail_symbols={"NVDA"}, lookup_fails=True)
        await release_queued_orders(h.store, h.events, flaky, "m-1")
        statuses = await _statuses(h)
        events = await h.store.events("m-1")
    assert statuses["NVDA"] is QueuedOrderStatus.UNCERTAIN
    assert _released(events, "NVDA")["status"] == "uncertain"


async def test_stuck_sending_row_resolved_never_resent(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        nvda = next(q for q in await h.store.queued_orders("m-1") if q.symbol == "NVDA")
        assert await h.store.claim_queued_order(nvda.queue_id)  # a crash mid-send
        flaky = Flaky(h.trading, fail_symbols=set())
        outcomes = await resolve_stuck_sends(h.store, h.events, flaky, "m-1")
        statuses = await _statuses(h)
    assert flaky.placed == []
    assert [o.status for o in outcomes] == ["failed"]
    assert statuses["NVDA"] is QueuedOrderStatus.FAILED
    assert statuses["MSFT"] is QueuedOrderStatus.QUEUED


async def test_meeting_with_only_a_stuck_row_is_released(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        for queued in await h.store.queued_orders("m-1"):
            assert await h.store.claim_queued_order(queued.queue_id)
        waiting = await h.store.meetings_with_queued_orders()
        flaky = Flaky(h.trading, fail_symbols=set())
        await release_queued_orders(h.store, h.events, flaky, "m-1")
        statuses = await _statuses(h)
    assert waiting == ["m-1"]
    assert flaky.placed == []
    assert set(statuses.values()) == {QueuedOrderStatus.FAILED}


# --- final review I1: the broker's own status decides, newest order first ----------


class _Listed(Flaky):
    """A send that raises while the broker lists given orders for it."""

    def __init__(self, real: McpBrokerGateway, listed: list[dict[str, Any]]) -> None:
        super().__init__(real, fail_symbols={"NVDA", "MSFT"})
        self.listed = listed

    async def get_orders(self) -> list[dict[str, Any]]:
        return self.listed


async def test_send_error_on_a_refused_order_is_rejected_not_sent(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        nvda = next(q for q in await h.store.queued_orders("m-1") if q.symbol == "NVDA")
        listed = [
            {"decision_id": nvda.decision_id, "status": "rejected", "order_id": "o-1"}
        ]
        await release_queued_orders(
            h.store, h.events, _Listed(h.trading, listed), "m-1"
        )
        statuses = await _statuses(h)
    assert statuses["NVDA"] is QueuedOrderStatus.REJECTED


async def test_send_error_takes_the_newest_matching_order(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        nvda = next(q for q in await h.store.queued_orders("m-1") if q.symbol == "NVDA")
        listed = [
            {"decision_id": nvda.decision_id, "status": "rejected", "order_id": "o-1"},
            {"decision_id": nvda.decision_id, "status": "submitted", "order_id": "o-2"},
        ]
        await release_queued_orders(
            h.store, h.events, _Listed(h.trading, listed), "m-1"
        )
        statuses = await _statuses(h)
        events = await h.store.events("m-1")
    assert statuses["NVDA"] is QueuedOrderStatus.SENT
    assert _released(events, "NVDA")["order_id"] == "o-2"


async def test_send_error_on_an_uncertain_order_stays_uncertain(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await _queue_two(h)
        nvda = next(q for q in await h.store.queued_orders("m-1") if q.symbol == "NVDA")
        listed = [
            {"decision_id": nvda.decision_id, "status": "uncertain", "order_id": "o-1"}
        ]
        await release_queued_orders(
            h.store, h.events, _Listed(h.trading, listed), "m-1"
        )
        statuses = await _statuses(h)
    assert statuses["NVDA"] is QueuedOrderStatus.UNCERTAIN
