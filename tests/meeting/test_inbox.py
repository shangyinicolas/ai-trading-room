import asyncio
from pathlib import Path

from meeting.decisions import ManagerRouting, Modification, ModificationField
from meeting.events import EventLog, EventType
from meeting.inbox import Inbox, UserMessage
from meeting.inbox_handling import apply_message_to_finished_meeting
from meeting.store import QueuedOrderStatus
from tests.meeting.harness import (
    BEFORE_OPEN,
    Harness,
    buy,
    fake_llm,
    meeting_harness,
    of_type,
)


def inbox_with(*texts: str) -> Inbox:
    inbox = Inbox()
    for text in texts:
        inbox.put(UserMessage.parse(text))
    return inbox


def route(**fields: object) -> ManagerRouting:
    return ManagerRouting.model_validate(fields)


def modify(field: ModificationField, value: str | None = None) -> ManagerRouting:
    return ManagerRouting(
        action="modify",
        modification=Modification(symbol="NVDA", field=field, value=value),
    )


async def _send_when_countdown_starts(
    events: EventLog, inbox: Inbox, text: str
) -> None:
    subscription = events.subscribe()
    async for event in subscription:
        if event.type is EventType.COUNTDOWN and event.content["state"] == "started":
            inbox.put(UserMessage.parse(text))
            break
    subscription.close()


def test_user_message_parses_leading_mention() -> None:
    assert UserMessage.parse("@Trader why?") == UserMessage(
        text="why?", mention="Trader"
    )
    assert UserMessage.parse("no mention @x") == UserMessage(text="no mention @x")


async def test_plain_message_becomes_note_visible_to_later_roles(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm()
        ctx = h.context("m-1", "premarket", llm, inbox=inbox_with("Watch the Fed"))
        events = await h.run(ctx, ["NVDA"])
    (message,) = of_type(events, EventType.USER_MESSAGE)
    assert message.sender == "user"
    trader_call = next(c for c in llm.calls if c.role_id == "trader")
    assert "User note: Watch the Fed" in trader_call.messages


async def test_mention_gets_answer_and_meeting_resumes(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(trader=["Because momentum is strong."])
        ctx = h.context("m-1", "premarket", llm, inbox=inbox_with("@trader why?"))
        events = await h.run(ctx, ["NVDA"])
    (message,) = of_type(events, EventType.USER_MESSAGE)
    answer = next(e for e in events if e.parent_seq == message.seq)
    assert answer.sender == "trader"
    assert answer.content["text"] == "Because momentum is strong."
    assert of_type(events, EventType.STATUS)[-1].content["stage"] == "manager_close"


async def test_mention_by_display_name(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(portfolio_manager=["Sizing is modest."])
        inbox = inbox_with("@Portfolio_Manager how big?")
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    (message,) = of_type(events, EventType.USER_MESSAGE)
    answer = next(e for e in events if e.parent_seq == message.seq)
    assert answer.sender == "portfolio_manager"


async def test_unknown_mention_reports_error_and_continues(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm(), inbox=inbox_with("@ghost hi"))
        events = await h.run(ctx, ["NVDA"])
    (error,) = of_type(events, EventType.ERROR)
    assert "ghost" in error.content["message"]
    assert of_type(events, EventType.STATUS)[-1].content["stage"] == "manager_close"


async def test_ask_routes_to_target_role(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[route(action="ask", target_role="news_analyst")],
            news_analyst=["CPI is out tomorrow."],
        )
        inbox = inbox_with("any news risk?")
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    (message,) = of_type(events, EventType.USER_MESSAGE)
    answer = next(e for e in events if e.parent_seq == message.seq)
    assert answer.sender == "news_analyst"


async def test_modification_changes_final_decision(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(
            manager=[modify(ModificationField.TARGET_WEIGHT, "0.05")],
            trader=[buy("NVDA")],
            portfolio_manager=[buy("NVDA")],
        )
        inbox = inbox_with("cut NVDA to 5%")
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
        (queued,) = await h.store.queued_orders("m-1")
    assert queued.qty == 2
    applied = [
        e for e in of_type(events, EventType.MODIFICATION) if "applied" in e.content
    ]
    assert applied


async def test_unclear_modification_asks_back(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[route(action="clarify", question="Which symbol do you mean?")]
        )
        inbox = inbox_with("make it smaller")
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    (message,) = of_type(events, EventType.USER_MESSAGE)
    reply = next(e for e in events if e.parent_seq == message.seq)
    assert reply.sender == "manager"
    assert reply.content["text"] == "Which symbol do you mean?"


async def test_modification_for_unknown_symbol_is_refused(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[
                route(
                    action="modify",
                    modification=Modification(
                        symbol="TSLA", field=ModificationField.CANCEL
                    ),
                )
            ]
        )
        inbox = inbox_with("cancel TSLA")
        events = await h.run(h.context("m-1", "premarket", llm, inbox=inbox), ["NVDA"])
    assert any("TSLA" in e.content["message"] for e in of_type(events, EventType.ERROR))


async def _lite(h: Harness, llm: object, inbox: Inbox, seconds: int = 5) -> object:
    lite = h.meetings.meetings["lite"].model_copy(update={"countdown_s": seconds})
    return h.context("m-1", "lite", llm, inbox=inbox, kind_config=lite)  # type: ignore[arg-type]


async def test_countdown_cancel_skips_order(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[modify(ModificationField.CANCEL)],
            trader=[buy("NVDA")],
            portfolio_manager=[buy("NVDA")],
        )
        inbox = Inbox()
        ctx = await _lite(h, llm, inbox, seconds=30)
        events, _ = await asyncio.wait_for(
            asyncio.gather(
                h.run(ctx, ["NVDA"]),  # type: ignore[arg-type]
                _send_when_countdown_starts(h.events, inbox, "cancel it"),
            ),
            timeout=10,
        )
        orders = await h.broker.list_orders()
    states = [e.content["state"] for e in of_type(events, EventType.COUNTDOWN)]
    assert states == ["started", "cancelled"]
    assert of_type(events, EventType.ORDER_STATUS)[0].content["status"] == "none"
    assert orders == []


async def test_countdown_modification_restarts_timer(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[modify(ModificationField.TARGET_WEIGHT, "0.05")],
            trader=[buy("NVDA")],
            portfolio_manager=[buy("NVDA")],
        )
        inbox = Inbox()
        ctx = await _lite(h, llm, inbox, seconds=1)
        events, _ = await asyncio.gather(
            h.run(ctx, ["NVDA"]),  # type: ignore[arg-type]
            _send_when_countdown_starts(h.events, inbox, "only 5%"),
        )
        account = await h.readonly.get_account()
    states = [e.content["state"] for e in of_type(events, EventType.COUNTDOWN)]
    assert states == ["started", "restarted", "finished"]
    assert account.positions[0].qty == 2


async def test_cancel_queued_order_after_premarket_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        h.clock.set(BEFORE_OPEN)
        llm = fake_llm(trader=[buy("NVDA")], portfolio_manager=[buy("NVDA")])
        ctx = h.context("m-1", "premarket", llm)
        await h.run(ctx, ["NVDA"])
        llm.add_steps("manager", modify(ModificationField.CANCEL))
        await apply_message_to_finished_meeting(ctx, "don't buy NVDA")
        (queued,) = await h.store.queued_orders("m-1")
        events = await h.store.events("m-1")
    assert queued.status is QueuedOrderStatus.CANCELLED
    assert of_type(events, EventType.MODIFICATION)[-1].content["cancelled_queued"]


def test_plain_cancel_understands_the_usual_wordings() -> None:
    from meeting.inbox_handling import plain_cancel

    for text in ["cancel", "Cancel!", "don't buy NVDA, thanks", "cancel.", "Don't buy"]:
        assert plain_cancel(text, ["NVDA"], "NVDA") is not None, text
    assert plain_cancel("cancellation policy?", ["NVDA"], "NVDA") is None
    cancel_other = plain_cancel("cancel TSLA", ["NVDA"], "NVDA")
    assert cancel_other is not None
    assert cancel_other.symbol == "TSLA"
