"""Re-pricing rules at release, against a recording gateway."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from core.clock import FixedClock
from core.domain import Rating, Side
from meeting.broker_gateway import AccountInfo, BrokerGatewayError, OrderOutcome
from meeting.events import Event, EventLog, EventType
from meeting.graph import release_queued_orders
from meeting.store import MeetingStore, QueuedOrder, QueuedOrderStatus

OPEN = datetime(2026, 11, 18, 14, 31, tzinfo=UTC)
CAP = Decimal("0.05")


class _Gateway:
    """Hands out set quotes and records what would be sent to the broker."""

    def __init__(self, quotes: dict[str, Decimal]) -> None:
        self.quotes = quotes
        self.quote_error: Exception | None = None
        self.max_money: Decimal | None = None
        """Refuse orders costing more than this, like a position cap."""
        self.placed: list[tuple[str, Side, Decimal, Decimal]] = []

    async def get_account(self) -> AccountInfo:
        raise NotImplementedError

    async def get_quote(self, symbol: str) -> Decimal | None:
        if self.quote_error is not None:
            raise self.quote_error
        return self.quotes.get(symbol)

    async def get_orders(self) -> list[dict[str, Any]]:
        return []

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
        if self.max_money is not None and qty * limit_price_usd > self.max_money:
            return OrderOutcome(None, "rejected", ("position cap",))
        self.placed.append((symbol, side, qty, limit_price_usd))
        return OrderOutcome(f"o-{len(self.placed)}", "submitted", ())


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


@pytest.fixture
def log(store: MeetingStore) -> EventLog:
    return EventLog(store, FixedClock(OPEN))


async def _queue(
    store: MeetingStore,
    symbol: str = "NVDA",
    *,
    side: Side = Side.BUY,
    qty: str = "10",
    limit: str = "100.00",
) -> None:
    await store.add_queued_order(
        QueuedOrder(
            queue_id=f"q-{symbol}",
            meeting_id="m-1",
            decision_id=f"d-{symbol}",
            symbol=symbol,
            side=side,
            qty=Decimal(qty),
            limit_price_usd=Decimal(limit),
            rating=Rating.BUY if side is Side.BUY else Rating.SELL,
            status=QueuedOrderStatus.QUEUED,
            created_at=OPEN,
        )
    )


async def _release(
    store: MeetingStore, log: EventLog, gateway: _Gateway
) -> list[OrderOutcome]:
    return await release_queued_orders(
        store, log, gateway, "m-1", reprice_max_gap_pct=CAP
    )


async def _statuses(store: MeetingStore) -> dict[str, QueuedOrderStatus]:
    return {q.symbol: q.status for q in await store.queued_orders("m-1")}


def _last_status(events: list[Event]) -> dict[str, Any]:
    return [e for e in events if e.type is EventType.ORDER_STATUS][-1].content


async def test_quote_failure_cancels_instead_of_leaving_it_sending(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store)
    gateway = _Gateway({})
    gateway.quote_error = BrokerGatewayError("get_quote failed: timeout")
    outcomes = await _release(store, log, gateway)
    assert outcomes == []
    assert gateway.placed == []
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.CANCELLED}
    last = _last_status(await store.events("m-1"))
    assert last["status"] == "cancelled"
    assert "quote" in last["reasons"][0]
    assert "timeout" in last["reasons"][0]


async def test_one_share_buy_keeps_its_share_within_the_gap_cap(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store, qty="1")
    gateway = _Gateway({"NVDA": Decimal("100.01")})
    await _release(store, log, gateway)
    assert gateway.placed == [("NVDA", Side.BUY, Decimal(1), Decimal("100.01"))]
    last = _last_status(await store.events("m-1"))
    assert last["extra_cost_usd"] == "0.01"
    assert "requantified_from" not in last


async def test_fractional_buy_keeps_its_quantity(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store, qty="2.5")
    gateway = _Gateway({"NVDA": Decimal(103)})
    await _release(store, log, gateway)
    assert gateway.placed == [("NVDA", Side.BUY, Decimal("2.5"), Decimal("103.00"))]
    assert _last_status(await store.events("m-1"))["extra_cost_usd"] == "7.50"


async def test_missing_quote_sends_the_old_limit_and_says_why(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store)
    gateway = _Gateway({})
    await _release(store, log, gateway)
    assert gateway.placed == [("NVDA", Side.BUY, Decimal(10), Decimal("100.00"))]
    last = _last_status(await store.events("m-1"))
    assert "no quote" in last["reprice_skipped"]


async def test_non_positive_limit_is_not_re_priced_and_says_why(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store, limit="0")
    gateway = _Gateway({"NVDA": Decimal(100)})
    await _release(store, log, gateway)
    assert gateway.placed == [("NVDA", Side.BUY, Decimal(10), Decimal(0))]
    last = _last_status(await store.events("m-1"))
    assert "limit" in last["reprice_skipped"]


@pytest.mark.parametrize("quote", ["104", "97"])
async def test_sell_moves_to_the_quote_and_keeps_its_quantity(
    store: MeetingStore, log: EventLog, quote: str
) -> None:
    await _queue(store, side=Side.SELL)
    gateway = _Gateway({"NVDA": Decimal(quote)})
    await _release(store, log, gateway)
    assert gateway.placed == [
        ("NVDA", Side.SELL, Decimal(10), Decimal(quote).quantize(Decimal("0.01")))
    ]


async def test_big_gap_down_is_cancelled(store: MeetingStore, log: EventLog) -> None:
    await _queue(store)
    gateway = _Gateway({"NVDA": Decimal(92)})
    outcomes = await _release(store, log, gateway)
    assert outcomes == []
    assert gateway.placed == []
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.CANCELLED}
    assert "-8.0%" in _last_status(await store.events("m-1"))["reasons"][0]


async def test_gap_exactly_at_the_cap_is_still_sent(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store)
    gateway = _Gateway({"NVDA": Decimal(105)})
    await _release(store, log, gateway)
    # Exactly 5% up is within the cap: same 10 shares, 50 USD more.
    assert gateway.placed == [("NVDA", Side.BUY, Decimal(10), Decimal("105.00"))]
    assert _last_status(await store.events("m-1"))["extra_cost_usd"] == "50.00"


async def test_release_retried_after_a_partial_failure_sends_each_order_once(
    store: MeetingStore, log: EventLog, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _queue(store, "NVDA")
    await _queue(store, "AAPL")
    gateway = _Gateway({"NVDA": Decimal(100), "AAPL": Decimal(100)})
    append = log.append
    failed: list[bool] = []

    async def fail_once(*args: Any, **kwargs: Any) -> Event:
        if not failed:
            failed.append(True)
            raise OSError("disk hiccup")
        return await append(*args, **kwargs)

    monkeypatch.setattr(log, "append", fail_once)
    with pytest.raises(OSError, match="disk hiccup"):
        await _release(store, log, gateway)
    assert [p[0] for p in gateway.placed] == ["NVDA"]
    assert await _statuses(store) == {
        "NVDA": QueuedOrderStatus.SENT,
        "AAPL": QueuedOrderStatus.QUEUED,
    }
    outcomes = await _release(store, log, gateway)
    assert len(outcomes) == 1
    assert [p[0] for p in gateway.placed] == ["NVDA", "AAPL"]
    assert set((await _statuses(store)).values()) == {QueuedOrderStatus.SENT}


async def test_refused_buy_retries_once_with_the_same_money(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store, qty="10")
    gateway = _Gateway({"NVDA": Decimal(103)})
    gateway.max_money = Decimal(1000)
    outcomes = await _release(store, log, gateway)
    # 1000 USD at 103 is 9.7: 9 whole shares on the retry.
    assert gateway.placed == [("NVDA", Side.BUY, Decimal(9), Decimal("103.00"))]
    assert [o.status for o in outcomes] == ["submitted"]
    last = _last_status(await store.events("m-1"))
    assert last["requantified_from"] == "10"
    assert last["first_try_rejected"] == "position cap"
    assert last["extra_cost_usd"] == "0.00"
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.SENT}


async def test_refused_one_share_buy_has_no_smaller_retry(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store, qty="1")
    gateway = _Gateway({"NVDA": Decimal(103)})
    gateway.max_money = Decimal(100)
    outcomes = await _release(store, log, gateway)
    assert gateway.placed == []
    assert [o.status for o in outcomes] == ["rejected"]
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.REJECTED}


async def test_refused_sell_is_not_retried(store: MeetingStore, log: EventLog) -> None:
    await _queue(store, side=Side.SELL)
    gateway = _Gateway({"NVDA": Decimal(103)})
    gateway.max_money = Decimal(100)
    await _release(store, log, gateway)
    assert gateway.placed == []


# --- a sell has nothing to chase ------------------------------------------


@pytest.mark.parametrize(("quote", "limit"), [("92", "92.00"), ("108", "108.00")])
async def test_sell_beyond_gap_is_sent_at_quote(
    store: MeetingStore, log: EventLog, quote: str, limit: str
) -> None:
    await _queue(store, side=Side.SELL)
    gateway = _Gateway({"NVDA": Decimal(quote)})
    await _release(store, log, gateway)
    assert gateway.placed == [("NVDA", Side.SELL, Decimal(10), Decimal(limit))]
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.SENT}
    last = _last_status(await store.events("m-1"))
    assert last["gap_pct"] == f"{(Decimal(quote) / 100 - 1) * 100:+.1f}"


async def test_buy_beyond_gap_still_cancelled(
    store: MeetingStore, log: EventLog
) -> None:
    await _queue(store)
    gateway = _Gateway({"NVDA": Decimal(108)})
    await _release(store, log, gateway)
    assert gateway.placed == []
    assert await _statuses(store) == {"NVDA": QueuedOrderStatus.CANCELLED}
