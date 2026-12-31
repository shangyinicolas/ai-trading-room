"""What happens to the user's messages.

Every message is recorded when it arrives. At each checkpoint it is handled: a
message naming a role gets that role's answer; a plain cancel ("cancel",
"don't buy") is understood without the LLM; anything else is routed by the Manager
as a note, a question for another role, a change, or a question back. A change
is applied as soon as the symbol has a final decision, and a queued pre-market
order can be cancelled until it is sent. Changes only ever alter decisions;
orders still pass the hard risk rules.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from meeting.context import MeetingContext
from meeting.decisions import ManagerRouting, Modification, ModificationField
from meeting.events import SYSTEM, USER, Event, EventType
from meeting.inbox import ChangeConfirmation, UserMessage
from meeting.llm import LlmRequest
from meeting.prompts import role_system_prompt
from meeting.stages import (
    EXECUTION,
    MANAGER,
    MeetingState,
    apply_pending_modifications,
    current_symbol,
    decision_id_for,
    final_decision,
    record_usage,
    speak,
)

logger = logging.getLogger(__name__)

_PLAIN_CANCEL = re.compile(
    r"^\s*(cancel|stop|don'?t buy|do not buy)"
    r"(\s|$|[,.!])",
    re.IGNORECASE,
)
_TICKER = re.compile(r"[A-Za-z][A-Za-z0-9.]*")


@dataclass
class Handled:
    """What handling one message changed."""

    update: dict[str, Any] = field(default_factory=dict[str, Any])
    touched_current: bool = False
    """A change was applied to the symbol under discussion."""
    is_unclear: bool = False
    """The message could not be understood; nothing was changed."""


def resolve_role(ctx: MeetingContext, typed: str) -> str | None:
    """Match ``@typed`` to a role id or display name, ignoring case and spacing."""

    def norm(text: str) -> str:
        return text.lower().replace(" ", "").replace("_", "").replace("-", "")

    wanted = norm(typed)
    for role in ctx.roles.roles:
        if role.id == ctx.reflection_coach:
            continue
        if wanted in (norm(role.id), norm(role.display_name)):
            return role.id
    return None


def plain_cancel(text: str, symbols: list[str], current: str) -> Modification | None:
    """A cancel understood without the LLM, for the named or current symbol.

    Cancelling must never depend on a model call succeeding.
    """
    if _PLAIN_CANCEL.match(text) is None:
        return None
    tokens = _TICKER.findall(text)
    in_meeting = [s for s in symbols if s in {t.upper() for t in tokens}]
    # An upper-case ticker that is not in this meeting must be refused, never
    # silently replaced by the symbol under discussion.
    elsewhere = [t for t in tokens if t.isupper() and t not in symbols]
    symbol = (in_meeting or elsewhere or [current])[0]
    return Modification(symbol=symbol, field=ModificationField.CANCEL)


async def record_message(
    ctx: MeetingContext, message: UserMessage, symbol: str | None
) -> Event:
    """The message's USER_MESSAGE event, written now if it was not yet."""
    if message.seq is not None:
        recorded = await ctx.store.get_event(ctx.meeting_id, message.seq)
        if recorded is not None:
            return recorded
    return await ctx.events.append(
        ctx.meeting_id,
        USER,
        EventType.USER_MESSAGE,
        {"text": message.text, "mention": message.mention},
        symbol=symbol,
    )


async def _route(
    ctx: MeetingContext, symbols: list[str], current: str, text: str
) -> ManagerRouting | None:
    """Ask the Manager how to handle a message; None if that failed."""
    manager = ctx.roles.get(MANAGER)
    request = LlmRequest(
        role_id=MANAGER,
        model=manager.model or "",
        system=await role_system_prompt(ctx, MANAGER),
        messages=[
            f"Meeting symbols: {', '.join(symbols)}; now on {current}.",
            f"Roles: {', '.join(sorted(ctx.roles.ids()))}.",
            f"User message: {text}",
            "Route it: note, ask (name target_role), modify (give a modification "
            "with symbol, field rating|target_weight|cancel and value), or clarify "
            "(give the question to ask the user).",
        ],
        symbol=current,
    )
    try:
        async with asyncio.timeout(ctx.kind_config.llm_timeout_s):
            routing, usage = await ctx.llm.structured(request, ManagerRouting)
    except Exception as error:
        logger.warning("manager could not route a message: %s", error)
        return None
    await record_usage(ctx, MANAGER, usage)
    return routing


async def _error(ctx: MeetingContext, message: Event, text: str) -> None:
    await ctx.events.append(
        ctx.meeting_id,
        SYSTEM,
        EventType.ERROR,
        {"message": text},
        symbol=message.symbol,
        parent_seq=message.seq,
    )


async def _answer(
    ctx: MeetingContext, state: MeetingState, role_id: str, text: str, message: Event
) -> None:
    symbol = current_symbol(state)
    work = state["work"].get(symbol, {})
    if role_id == EXECUTION:
        # The execution role is code: it reports facts, it does not converse.
        await ctx.events.append(
            ctx.meeting_id,
            EXECUTION,
            EventType.SPEECH,
            {"text": f"Order status: {work.get('order') or 'no order yet'}"},
            symbol=symbol,
            parent_seq=message.seq,
        )
        return
    await speak(
        ctx,
        role_id,
        symbol,
        [f"Meeting so far on {symbol}: {work}", f"The user asks you: {text}"],
        key=f"msg{message.seq}",
        parent_seq=message.seq,
    )


async def cancel_queued(ctx: MeetingContext, mod: Modification, message: Event) -> bool:
    """Cancel the symbol's queued pre-market order if it has not been sent."""
    queue_id = decision_id_for(ctx.meeting_id, mod.symbol)
    if not await ctx.store.cancel_queued_order(queue_id):
        await _error(ctx, message, f"the {mod.symbol} order has already been sent")
        return False
    await ctx.events.append(
        ctx.meeting_id,
        MANAGER,
        EventType.MODIFICATION,
        {"applied": mod.model_dump(mode="json"), "cancelled_queued": [queue_id]},
        symbol=mod.symbol,
        parent_seq=message.seq,
    )
    return True


async def _change(
    ctx: MeetingContext, state: MeetingState, mod: Modification, message: Event
) -> Handled:
    if mod.symbol not in state["symbols"]:
        await _error(ctx, message, f"{mod.symbol} is not in this meeting")
        return Handled()
    work = dict(state["work"].get(mod.symbol, {}))
    order = work.get("order")
    if order is not None:
        if order.get("status") == "queued" and mod.field is ModificationField.CANCEL:
            if await cancel_queued(ctx, mod, message):
                work["order"] = {**order, "status": "cancelled"}
                return Handled(update={"work": {**state["work"], mod.symbol: work}})
            return Handled()
        await _error(ctx, message, f"{mod.symbol} has already been executed")
        return Handled()
    await ctx.events.append(
        ctx.meeting_id,
        MANAGER,
        EventType.MODIFICATION,
        {"proposed": mod.model_dump(mode="json")},
        symbol=mod.symbol,
        parent_seq=message.seq,
    )
    await ctx.store.save_modification(
        meeting_id=ctx.meeting_id,
        symbol=mod.symbol,
        source_seq=message.seq,
        content=mod.model_dump(mode="json"),
        at=ctx.clock.now(),
    )
    work["pending_mods"] = [
        *work.get("pending_mods", []),
        {"mod": mod.model_dump(mode="json"), "source_seq": message.seq},
    ]
    # Final review C1: once a decision exists, apply at once so no stage between
    # here and execution can run on the unchanged decision.
    if "final" in work:
        work = await apply_pending_modifications(ctx, mod.symbol, work)
    return Handled(
        update={"work": {**state["work"], mod.symbol: work}},
        touched_current="final" in work and mod.symbol == current_symbol(state),
    )


async def _confirm(
    ctx: MeetingContext,
    state: MeetingState,
    answer: ChangeConfirmation,
    message: Event,
) -> Handled:
    """Apply or drop a change that waited for the user; no LLM."""
    for symbol, held in state["work"].items():
        waiting: list[dict[str, Any]] = held.get("awaiting", [])
        entry = next((e for e in waiting if e["source_seq"] == answer.source_seq), None)
        if entry is None:
            continue
        work = dict(held)
        work["awaiting"] = [e for e in waiting if e is not entry]
        if work.get("order") is not None:
            outcome = {"lapsed": entry["mod"], "reason": "the order step has passed"}
        elif answer.accept:
            work["pending_mods"] = [{**entry, "confirmed": True}]
            work = await apply_pending_modifications(ctx, symbol, work)
            return Handled(
                update={"work": {**state["work"], symbol: work}},
                touched_current=symbol == current_symbol(state),
            )
        else:
            outcome = {"dismissed": entry["mod"]}
        await ctx.events.append(
            ctx.meeting_id,
            MANAGER,
            EventType.MODIFICATION,
            {**outcome, "source_seq": answer.source_seq},
            symbol=symbol,
            parent_seq=message.seq,
        )
        return Handled(update={"work": {**state["work"], symbol: work}})
    await _error(ctx, message, "that change is no longer waiting; nothing was changed")
    return Handled()


async def handle_message(
    ctx: MeetingContext, state: MeetingState, message: UserMessage
) -> Handled:
    symbol = current_symbol(state)
    recorded = await record_message(ctx, message, symbol)
    if message.confirm is not None:
        return await _confirm(ctx, state, message.confirm, recorded)
    if message.mention is not None:
        role_id = resolve_role(ctx, message.mention)
        if role_id is None:
            await _error(ctx, recorded, f"there is no role called @{message.mention}")
        else:
            await _answer(ctx, state, role_id, message.text, recorded)
        return Handled()

    cancel = plain_cancel(message.text, state["symbols"], symbol)
    if cancel is not None:
        return await _change(ctx, state, cancel, recorded)

    routing = await _route(ctx, state["symbols"], symbol, message.text)
    if routing is None:
        await _error(ctx, recorded, "message not understood; nothing was changed")
        return Handled(is_unclear=True)
    match routing.action:
        case "ask":
            target = resolve_role(ctx, routing.target_role or "") or MANAGER
            await _answer(ctx, state, target, message.text, recorded)
        case "clarify":
            await ctx.events.append(
                ctx.meeting_id,
                MANAGER,
                EventType.SPEECH,
                {"text": routing.question or "Could you say more about that change?"},
                symbol=symbol,
                parent_seq=recorded.seq,
            )
        case "modify" if routing.modification is not None:
            return await _change(ctx, state, routing.modification, recorded)
        case _:
            await ctx.events.append(
                ctx.meeting_id,
                MANAGER,
                EventType.STATUS,
                {"noted": message.text},
                symbol=symbol,
                parent_seq=recorded.seq,
            )
            return Handled(update={"notes": [*state["notes"], message.text]})
    return Handled()


def _merged(state: MeetingState, update: dict[str, Any]) -> MeetingState:
    return MeetingState(**{**state, **update})  # type: ignore[typeddict-item]


async def inbox_checkpoint(ctx: MeetingContext, state: MeetingState) -> dict[str, Any]:
    """Run before every stage; cannot be disabled."""
    update: dict[str, Any] = {}
    for message in ctx.inbox.drain():
        handled = await handle_message(ctx, _merged(state, update), message)
        update.update(handled.update)
    return update


async def run_countdown_window(
    ctx: MeetingContext, state: MeetingState
) -> dict[str, Any]:
    """Wait before sending; a change restarts the wait, a cancel ends it.

    A message that cannot be understood during
    the wait holds the symbol: an unclear instruction must not let it trade.
    """
    seconds = ctx.kind_config.countdown_s or 0
    symbol = current_symbol(state)
    loop = asyncio.get_running_loop()

    async def announce(phase: str, remaining: float) -> None:
        await ctx.events.append(
            ctx.meeting_id,
            MANAGER,
            EventType.COUNTDOWN,
            {"seconds": round(remaining), "state": phase},
            symbol=symbol,
        )

    await announce("started", seconds)
    deadline = loop.time() + seconds
    update: dict[str, Any] = {}
    while (remaining := deadline - loop.time()) > 0:
        message = await ctx.inbox.wait(remaining)
        if message is None:
            break
        handled = await handle_message(ctx, _merged(state, update), message)
        update.update(handled.update)
        work = dict(_merged(state, update)["work"].get(symbol, {}))
        if handled.is_unclear:
            work["final"] = None
            update["work"] = {**_merged(state, update)["work"], symbol: work}
            await announce("cancelled", 0)
            return update
        if not handled.touched_current:
            continue
        if final_decision(work) is None:
            await announce("cancelled", 0)
            return update
        await announce("restarted", seconds)
        deadline = loop.time() + seconds
    await announce("finished", 0)
    return update


async def apply_message_to_finished_meeting(
    ctx: MeetingContext, text: str, recorded: Event | None = None
) -> None:
    """A message after a pre-market meeting ended: may cancel a queued order."""
    record = await ctx.store.get_meeting(ctx.meeting_id)
    symbols = list(record.symbols) if record else []
    current = symbols[0] if symbols else "?"
    if recorded is None:
        recorded = await ctx.events.append(
            ctx.meeting_id,
            USER,
            EventType.USER_MESSAGE,
            {"text": text, "mention": None},
        )
    mod = plain_cancel(text, symbols, current)
    if mod is None:
        routing = await _route(ctx, symbols or ["?"], current, text)
        mod = routing.modification if routing and routing.action == "modify" else None
    if mod is None:
        await ctx.events.append(
            ctx.meeting_id,
            MANAGER,
            EventType.SPEECH,
            {"text": "This meeting has ended; only queued orders can be cancelled."},
            parent_seq=recorded.seq,
        )
        return
    if mod.field is not ModificationField.CANCEL or mod.symbol not in symbols:
        await _error(ctx, recorded, f"no queued {mod.symbol} order can be changed")
        return
    await cancel_queued(ctx, mod, recorded)
