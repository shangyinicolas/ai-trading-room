from datetime import UTC, datetime
from pathlib import Path

from core.domain import Rating
from meeting.decisions import TradeDecision
from meeting.events import EventType
from meeting.graph import release_queued_orders
from meeting.store import QueuedOrderStatus
from tests.meeting.harness import buy, fake_llm, meeting_harness, of_type, senders

ANALYSTS = {
    "technical_analyst",
    "fundamentals_analyst",
    "news_analyst",
    "sentiment_analyst",
}


async def test_premarket_meeting_runs_every_stage_in_order(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        events = await h.run(h.context("m-1", "premarket", fake_llm()), ["NVDA"])
    order = senders(events)
    assert order[0] == "manager"
    assert set(order[1:5]) == ANALYSTS
    assert order[5:] == [
        "bull_researcher",
        "bear_researcher",
        "bull_researcher",
        "bear_researcher",
        "research_manager",
        "trader",
        "aggressive_risk",
        "conservative_risk",
        "neutral_risk",
        "portfolio_manager",
        "manager",
        "execution",
        "manager",
        "manager",
    ]
    assert [e.seq for e in events] == list(range(1, len(events) + 1))


async def test_lite_meeting_skips_sentiment_and_risk_debaters(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": 1})
        ctx = h.context("m-1", "lite", fake_llm(), kind_config=lite)
        events = await h.run(ctx, ["NVDA"])
    spoken = set(senders(events))
    assert "sentiment_analyst" not in spoken
    assert not spoken & {"aggressive_risk", "conservative_risk", "neutral_risk"}
    assert of_type(events, EventType.COUNTDOWN)


async def test_two_symbols_loop(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA", "SPY"])
    traders = [
        e.symbol for e in of_type(events, EventType.DECISION) if e.sender == "trader"
    ]
    assert traders == ["NVDA", "SPY"]
    assert sum(1 for c in llm.calls if c.role_id == "technical_analyst") == 2
    manager = [c for c in llm.calls if c.role_id == "manager"]
    checkpoints = [c for c in manager if any("Bench ids: " in m for m in c.messages)]
    # Per symbol: report and follow-up, plus three checkpoints; open and close.
    assert len(checkpoints) == 2 * 3
    assert len(manager) - len(checkpoints) == 2 * 2 + 2


async def test_analyst_failure_marks_absence_and_meeting_continues(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            news_analyst=[TimeoutError("model too slow"), TimeoutError("still slow")]
        )
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    (absence,) = of_type(events, EventType.ABSENCE)
    assert absence.sender == "news_analyst"
    assert absence.content["code"] == "timeout"
    assert absence.content["attempts"] == 2
    assert senders(events)[-1] == "manager"


async def test_a_timeout_that_clears_on_the_retry_is_not_an_absence(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(news_analyst=[TimeoutError("model too slow")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    assert of_type(events, EventType.ABSENCE) == []
    speech = [
        e for e in of_type(events, EventType.SPEECH) if e.sender == "news_analyst"
    ]
    assert speech
    assert speech[0].content["attempts"] == 2


async def test_trader_bad_output_retries_then_holds(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(trader=[ValueError("bad json"), ValueError("bad json again")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        queued = await h.store.queued_orders("m-1")
    trader_decision = next(
        e for e in of_type(events, EventType.DECISION) if e.sender == "trader"
    )
    assert trader_decision.content["rating"] == "hold"
    assert of_type(events, EventType.ERROR)
    assert sum(1 for c in llm.calls if c.role_id == "trader") == 2
    assert queued == []


async def test_pm_clamp_emits_event(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            trader=[buy("NVDA", "0.10")], portfolio_manager=[buy("NVDA", "0.20")]
        )
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
    pm_decision = next(
        e
        for e in of_type(events, EventType.DECISION)
        if e.sender == "portfolio_manager"
    )
    assert pm_decision.content["target_weight_pct"] == "0.10"
    assert pm_decision.content["clamped"] is True


BEFORE_OPEN = datetime(2026, 11, 18, 13, 45, tzinfo=UTC)  # 8:45 in New York


async def test_premarket_queues_orders_instead_of_sending(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        (queued,) = await h.store.queued_orders("m-1")
        broker_orders = await h.broker.list_orders()
    assert queued.status is QueuedOrderStatus.QUEUED
    assert queued.qty == 11
    assert queued.decision_id == "m-1:NVDA"
    assert broker_orders == []
    order_event = of_type(events, EventType.ORDER_STATUS)[0]
    assert order_event.content["status"] == "queued"


async def test_release_queued_orders_sends_them(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        outcomes = await release_queued_orders(h.store, h.events, h.trading, "m-1")
        (queued,) = await h.store.queued_orders("m-1")
        account = await h.readonly.get_account()
        events = await h.store.events("m-1")
    assert [o.status for o in outcomes] == ["filled"]
    assert queued.status is QueuedOrderStatus.SENT
    assert account.positions[0].symbol == "NVDA"
    assert of_type(events, EventType.ORDER_STATUS)[-1].content["status"] == "filled"


async def test_lite_meeting_sends_order_after_countdown(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": 1})
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        events = await h.run(h.context("m-1", "lite", llm, kind_config=lite), ["NVDA"])
        account = await h.readonly.get_account()
    assert account.positions[0].qty == 11
    assert of_type(events, EventType.ORDER_STATUS)[0].content["status"] == "filled"


async def test_llm_usage_recorded_per_call(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        usd, aud = await h.store.llm_cost_totals("m-1")
        rows = await h.store.llm_usage_count("m-1")
    assert rows == len(llm.calls)
    assert usd > 0
    assert aud > usd


async def test_decision_saved_with_stable_id(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        saved = await h.store.get_decision("m-1:NVDA")
    assert saved is not None
    assert TradeDecision.model_validate(saved["final"]).rating is Rating.BUY


async def test_premarket_meeting_in_session_sends_at_once(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:  # the harness clock is 15:00 NY
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        events = await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        queued = await h.store.queued_orders("m-1")
        broker_orders = await h.broker.list_orders()
    assert queued == []
    assert len(broker_orders) == 1
    assert of_type(events, EventType.ORDER_STATUS)[0].content["status"] == "filled"


async def test_newer_queued_order_replaces_an_older_one_for_the_symbol(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        for meeting_id in ("m-1", "m-2"):
            llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
            await h.run(h.context(meeting_id, "premarket", llm), ["NVDA"])
        older = await h.store.queued_orders("m-1")
        newer = await h.store.queued_orders("m-2")
    assert [q.status for q in older] == [QueuedOrderStatus.CANCELLED]
    assert [q.status for q in newer] == [QueuedOrderStatus.QUEUED]


async def test_sending_in_session_cancels_an_older_queued_order(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        await h.run(h.context("m-1", "premarket", llm), ["NVDA"])
        h.clock.set(datetime(2026, 11, 18, 15, 0, tzinfo=UTC))  # 10:00 New York
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        await h.run(h.context("m-2", "premarket", llm), ["NVDA"])
        older = await h.store.queued_orders("m-1")
    assert [q.status for q in older] == [QueuedOrderStatus.CANCELLED]
