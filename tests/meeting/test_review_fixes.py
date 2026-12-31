"""Reproductions of the phase 1B final review findings (C1, C2, I1 to I6)."""

import asyncio
import contextlib
from decimal import Decimal
from pathlib import Path
from typing import Any

from core.domain import Rating, Side
from meeting.broker_gateway import AccountInfo, OrderOutcome, PositionInfo
from meeting.decisions import (
    ManagerRouting,
    Modification,
    ModificationField,
    TradeDecision,
    apply_modification,
)
from meeting.events import EventLog, EventType
from meeting.execution import prepare_order
from meeting.graph import release_queued_orders
from meeting.inbox import Inbox, UserMessage
from meeting.store import QueuedOrderStatus
from tests.meeting.harness import BEFORE_OPEN, buy, fake_llm, meeting_harness, of_type
from tests.meeting.test_runner import runner_for


async def _send_at_stage(
    events: EventLog,
    inbox: Inbox,
    stage: str,
    text: str,
    symbol: str | None = None,
) -> None:
    subscription = events.subscribe()
    async for event in subscription:
        if (
            event.type is EventType.STATUS
            and event.content["stage"] == stage
            and (symbol is None or event.symbol == symbol)
        ):
            inbox.put(UserMessage.parse(text))
            break
    subscription.close()


async def _send_at_countdown(events: EventLog, inbox: Inbox, texts: list[str]) -> None:
    """Send one text when the countdown starts and each later one on restart."""
    subscription = events.subscribe()
    pending = list(texts)
    async for event in subscription:
        if event.type is EventType.COUNTDOWN and event.content["state"] in (
            "started",
            "restarted",
        ):
            inbox.put(UserMessage.parse(pending.pop(0)))
            if not pending:
                break
    subscription.close()


def _weight(value: str) -> ManagerRouting:
    return ManagerRouting(
        action="modify",
        modification=Modification(
            symbol="NVDA", field=ModificationField.TARGET_WEIGHT, value=value
        ),
    )


# --- C1: a change drained right before execution is applied --------------------


async def test_cancel_during_manager_report_skips_premarket_order(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        inbox = Inbox()
        ctx = h.context("m-1", "premarket", llm, inbox=inbox)
        events, _ = await asyncio.gather(
            h.run(ctx, ["NVDA"]),
            _send_at_stage(h.events, inbox, "manager_report", "cancel"),
        )
        queued = await h.store.queued_orders("m-1")
    assert queued == []
    assert of_type(events, EventType.ORDER_STATUS)[0].content["status"] == "none"


async def test_cancel_during_manager_report_skips_lite_order(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": 1})
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        inbox = Inbox()
        ctx = h.context("m-1", "lite", llm, inbox=inbox, kind_config=lite)
        await asyncio.gather(
            h.run(ctx, ["NVDA"]),
            _send_at_stage(h.events, inbox, "manager_report", "cancel"),
        )
        orders = await h.broker.list_orders()
    assert orders == []


# --- C2: the order side follows the rating ------------------------------------


def _held_account() -> AccountInfo:
    return AccountInfo(
        cash_usd=Decimal("8200"),
        equity_usd=Decimal("10000"),
        effective_equity_usd=Decimal("10000"),
        positions=(
            PositionInfo(
                symbol="NVDA",
                qty=Decimal("10"),
                avg_cost_usd=Decimal("170"),
                price_usd=Decimal("180"),
                weight_pct=Decimal("0.18"),
            ),
        ),
    )


def _decision(rating: Rating, weight: str) -> TradeDecision:
    return TradeDecision(
        symbol="NVDA",
        rating=rating,
        target_weight_pct=weight,
        rationale="r",
        confidence="0.5",
    )


def test_buy_rating_never_sells(universe: object, risk: object) -> None:
    order = prepare_order(
        _decision(Rating.BUY, "0"),
        _held_account(),
        Decimal("180"),
        universe=universe,  # type: ignore[arg-type]
        risk=risk,  # type: ignore[arg-type]
        allow_fractional_shares=False,
    )
    assert order is None


def test_sell_rating_never_buys(universe: object, risk: object) -> None:
    empty = AccountInfo(
        cash_usd=Decimal("10000"),
        equity_usd=Decimal("10000"),
        effective_equity_usd=Decimal("10000"),
        positions=(),
    )
    order = prepare_order(
        _decision(Rating.UNDERWEIGHT, "0.2"),
        empty,
        Decimal("180"),
        universe=universe,  # type: ignore[arg-type]
        risk=risk,  # type: ignore[arg-type]
        allow_fractional_shares=False,
    )
    assert order is None or order.side is Side.SELL


def test_raising_rating_on_zero_weight_lifts_weight_to_rating_ceiling() -> None:
    mod = Modification(symbol="NVDA", field=ModificationField.RATING, value="buy")
    modified = apply_modification(_decision(Rating.HOLD, "0"), mod)
    assert modified is not None
    assert modified.rating is Rating.BUY
    assert modified.target_weight() == Decimal("1")


# --- I1: releasing queued orders cannot race a cancel -------------------------


class _SlowGateway:
    """Blocks the first order until told to continue."""

    def __init__(self, inner: object) -> None:
        self._inner = inner
        self.first_order_started = asyncio.Event()
        self.release = asyncio.Event()
        self.sent: list[str] = []

    async def get_account(self) -> AccountInfo:
        return await self._inner.get_account()  # type: ignore[attr-defined]

    async def get_quote(self, symbol: str) -> Decimal | None:
        return await self._inner.get_quote(symbol)  # type: ignore[attr-defined]

    async def get_orders(self) -> list[dict[str, Any]]:
        return await self._inner.get_orders()  # type: ignore[attr-defined]

    async def place_order(self, **kwargs: object) -> OrderOutcome:
        if not self.first_order_started.is_set():
            self.first_order_started.set()
            await self.release.wait()
        self.sent.append(str(kwargs["symbol"]))
        return await self._inner.place_order(**kwargs)  # type: ignore[attr-defined]


async def test_release_skips_order_cancelled_while_releasing(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(
            trader=[buy("NVDA"), buy("SPY")],
            portfolio_manager=[buy("NVDA"), buy("SPY")],
        )
        await h.run(h.context("m-1", "premarket", llm), ["NVDA", "SPY"])
        slow = _SlowGateway(h.trading)
        releasing = asyncio.create_task(
            release_queued_orders(h.store, h.events, slow, "m-1")
        )
        await slow.first_order_started.wait()
        assert await h.store.cancel_queued_order("m-1:SPY")
        slow.release.set()
        await releasing
        statuses = {q.symbol: q.status for q in await h.store.queued_orders("m-1")}
    assert slow.sent == ["NVDA"]
    assert statuses == {
        "NVDA": QueuedOrderStatus.SENT,
        "SPY": QueuedOrderStatus.CANCELLED,
    }


async def test_release_twice_sends_once(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        first, second = await asyncio.gather(
            release_queued_orders(h.store, h.events, h.trading, "m-1"),
            release_queued_orders(h.store, h.events, h.trading, "m-1"),
        )
    assert len(first) + len(second) == 1


# --- I2: cancelling an earlier symbol's queued order mid-meeting --------------


async def test_premarket_cancel_of_earlier_symbol_cancels_its_queued_order(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        inbox = Inbox()
        ctx = h.context("m-1", "premarket", llm, inbox=inbox)
        events, _ = await asyncio.gather(
            h.run(ctx, ["NVDA", "SPY"]),
            _send_at_stage(h.events, inbox, "analysts", "don't buy NVDA", symbol="SPY"),
        )
        statuses = {q.symbol: q.status for q in await h.store.queued_orders("m-1")}
    assert statuses["NVDA"] is QueuedOrderStatus.CANCELLED
    assert not of_type(events, EventType.ERROR)


# --- I3: messages are recorded on receipt and never vanish ---------------------


async def test_message_during_manager_close_cancels_queued_order(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        runner = runner_for(h, llm)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="test")

        async def send_when_closing() -> None:
            subscription = h.events.subscribe()
            async for event in subscription:
                if event.type is EventType.STATUS and event.content["stage"] == (
                    "manager_close"
                ):
                    await runner.post_message(meeting_id, "cancel NVDA")
                    break
            subscription.close()

        await asyncio.gather(runner.wait(meeting_id), send_when_closing())
        (queued,) = await h.store.queued_orders(meeting_id)
        events = await h.store.events(meeting_id)
        await runner.close()
    assert [e.content["text"] for e in of_type(events, EventType.USER_MESSAGE)] == [
        "cancel NVDA"
    ]
    assert queued.status is QueuedOrderStatus.CANCELLED


async def test_post_message_is_recorded_immediately(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm(), countdown_s=None)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="test")
        await runner.post_message(meeting_id, "hello")
        recorded = of_type(await h.store.events(meeting_id), EventType.USER_MESSAGE)
        await runner.wait(meeting_id)
        await runner.close()
    assert [e.content["text"] for e in recorded] == ["hello"]


# --- I4: a failed routing call never silently drops a change -------------------


async def test_routing_failure_reports_error(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(manager=[RuntimeError("router down")])
        inbox = Inbox()
        inbox.put(UserMessage.parse("trim it a little"))
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    errors = of_type(events, EventType.ERROR)
    assert any("not understood" in e.content["message"] for e in errors)


async def test_routing_failure_during_countdown_holds_symbol(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": 30})
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        inbox = Inbox()
        ctx = h.context("m-1", "lite", llm, inbox=inbox, kind_config=lite)

        async def fail_routing_then_send() -> None:
            subscription = h.events.subscribe()
            async for event in subscription:
                if event.type is EventType.COUNTDOWN:
                    # Added now so the Manager's earlier speech does not use it.
                    llm.add_steps("manager", RuntimeError("router down"))
                    inbox.put(UserMessage.parse("trim it a little"))
                    break
            subscription.close()

        await asyncio.wait_for(
            asyncio.gather(h.run(ctx, ["NVDA"]), fail_routing_then_send()),
            timeout=10,
        )
        orders = await h.broker.list_orders()
    assert orders == []


# --- I5: two changes in one countdown both leave an applied event --------------


async def test_two_changes_in_one_countdown_both_applied(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": 1})
        llm = fake_llm(
            trader=[buy("NVDA")],
            portfolio_manager=[buy("NVDA")],
            manager=[_weight("0.10"), _weight("0.05")],
        )
        inbox = Inbox()
        ctx = h.context("m-1", "lite", llm, inbox=inbox, kind_config=lite)
        events, _ = await asyncio.gather(
            h.run(ctx, ["NVDA"]),
            _send_at_countdown(h.events, inbox, ["make it 10%", "no, 5%"]),
        )
    applied = [
        e.content["applied"]["value"]
        for e in of_type(events, EventType.MODIFICATION)
        if "applied" in e.content
    ]
    assert applied == ["0.10", "0.05"]


# --- I6: routing calls are counted in LLM usage ---------------------------------


async def test_routing_call_usage_is_recorded(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        inbox = Inbox()
        inbox.put(UserMessage.parse("just a note"))
        await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
        rows = await h.store.llm_usage_count("m-1")
    assert rows == len(llm.calls)


async def test_message_unanswered_at_crash_is_handled_after_resume(
    tmp_path: Path,
) -> None:
    from tests.meeting.test_runner import SimulatedCrash

    async with meeting_harness(tmp_path) as h:
        crashing = fake_llm(manager=[SimulatedCrash()])
        first = runner_for(h, crashing)
        meeting_id = await first.start("premarket", ["NVDA"], trigger="test")
        await first.post_message(meeting_id, "keep an eye on rates")
        with contextlib.suppress(SimulatedCrash):
            await first.wait(meeting_id)
        second = runner_for(h, fake_llm())
        assert await second.resume_unfinished() == [meeting_id]
        await second.wait(meeting_id)
        events = await h.store.events(meeting_id)
        await second.close()
    (message,) = of_type(events, EventType.USER_MESSAGE)
    assert any(e.parent_seq == message.seq for e in events)


async def test_post_message_returns_its_event_number_and_records_the_source(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm(), countdown_s=None)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="test")
        seq = await runner.post_message(meeting_id, "hello", via="telegram")
        recorded = of_type(await h.store.events(meeting_id), EventType.USER_MESSAGE)
        await runner.wait(meeting_id)
        await runner.close()
    assert [e.seq for e in recorded] == [seq]
    assert recorded[0].content["via"] == "telegram"
