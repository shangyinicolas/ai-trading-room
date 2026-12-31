"""A chat change that adds risk waits for the user's confirmation."""

import asyncio
from pathlib import Path

from core.domain import Rating
from meeting.decisions import (
    ModificationField,
    TradeDecision,
    adds_risk,
    hold_decision,
)
from meeting.events import Event, EventLog, EventType
from meeting.inbox import ChangeConfirmation, Inbox, UserMessage
from tests.meeting.harness import fake_llm, meeting_harness, of_type
from tests.meeting.test_inbox import _lite, modify  # pyright: ignore[reportPrivateUsage]


def _decision(rating: Rating, weight: str) -> TradeDecision:
    return TradeDecision(
        symbol="NVDA",
        rating=rating,
        target_weight_pct=weight,
        rationale="t",
        confidence="0.5",
    )


def test_adds_risk() -> None:
    hold = _decision(Rating.HOLD, "0.05")
    assert adds_risk(hold, _decision(Rating.BUY, "0.05"))
    assert not adds_risk(_decision(Rating.BUY, "0.05"), hold)
    assert adds_risk(hold, _decision(Rating.HOLD, "0.10"))
    assert not adds_risk(_decision(Rating.HOLD, "0.10"), hold)
    assert not adds_risk(hold, None)


async def _answer_when_waiting(
    events: EventLog, inbox: Inbox, *, accept: bool | None
) -> None:
    """Send the raise at the countdown; confirm or dismiss it once it waits."""
    subscription = events.subscribe()
    async for event in subscription:
        if event.type is EventType.COUNTDOWN and event.content["state"] == "started":
            inbox.put(UserMessage.parse("buy NVDA instead"))
        if (
            event.type is EventType.MODIFICATION
            and "awaiting_confirmation" in event.content
        ):
            if accept is not None:
                inbox.put(
                    UserMessage(
                        text="confirm" if accept else "dismiss",
                        confirm=ChangeConfirmation(
                            source_seq=event.content["source_seq"], accept=accept
                        ),
                    )
                )
            break
    subscription.close()


async def _run(tmp_path: Path, accept: bool | None) -> tuple[list[Event], int]:
    async with meeting_harness(tmp_path) as h:
        llm = fake_llm(
            manager=[modify(ModificationField.RATING, "buy")],
            trader=[hold_decision("NVDA", "wait")],
            portfolio_manager=[hold_decision("NVDA", "wait")],
        )
        inbox = Inbox()
        ctx = await _lite(h, llm, inbox, seconds=2)
        events, _ = await asyncio.wait_for(
            asyncio.gather(
                h.run(ctx, ["NVDA"]),  # type: ignore[arg-type]
                _answer_when_waiting(h.events, inbox, accept=accept),
            ),
            timeout=20,
        )
        account = await h.readonly.get_account()
    return events, len(account.positions)


def _modifications(events: list[Event]) -> list[dict[str, object]]:
    return [e.content for e in of_type(events, EventType.MODIFICATION)]


async def test_chat_raise_waits_and_lapses_without_confirmation(tmp_path: Path) -> None:
    events, held = await _run(tmp_path, accept=None)
    kinds = [next(iter(c)) for c in _modifications(events)]
    assert "awaiting_confirmation" in kinds
    assert "applied" not in kinds
    assert "lapsed" in kinds
    assert held == 0


async def test_confirm_applies_the_raise(tmp_path: Path) -> None:
    events, held = await _run(tmp_path, accept=True)
    kinds = [next(iter(c)) for c in _modifications(events)]
    assert "applied" in kinds
    assert held == 1


async def test_dismiss_drops_the_raise(tmp_path: Path) -> None:
    events, held = await _run(tmp_path, accept=False)
    kinds = [next(iter(c)) for c in _modifications(events)]
    assert "dismissed" in kinds
    assert "applied" not in kinds
    assert held == 0
