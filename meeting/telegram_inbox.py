"""Your replies on Telegram, taken into the meeting (Telegram reply design 6-8).

One task long-polls ``getUpdates``. Only messages from the owner's own private
chat are read; anything else is ignored and counted. A message goes to the
meeting it replies to (a push remembers its meeting), else the newest running
meeting, else the newest one that ended within the window, else nothing: no
account answer is ever sent to Telegram, so there is no meeting-less Q&A here.
The answers come back as replies; a change that needs confirming comes with
two buttons that do what the web page's Confirm and Dismiss do.

Nothing here places an order or reads the account. Whatever a message may change
is decided by the same code a web message reaches (``MeetingRunner``).
"""

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, Protocol

from core.clock import Clock
from meeting.events import Event, EventLog, EventType
from meeting.role_lines import scrub_account_talk
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from notify.models import clip
from notify.render import tg_text
from notify.settings import NotifyPrefs, TelegramInbound
from notify.telegram_api import TelegramClient

logger = logging.getLogger(__name__)

OFFSET_KEY = "update_offset"
MAX_TEXT = 500
"""Longest message taken from you; the rest is cut."""
REPLY_LIMIT = 3500
"""Longest reply sent back (Telegram allows 4096)."""
QUIET_S = 4.0
"""After an answer, how long to wait for more answers to the same message."""
_BACKOFF_START_S = 5.0
_BACKOFF_MAX_S = 60.0
_CALLBACK_MAX_BYTES = 64


class Runner(Protocol):
    """The part of ``MeetingRunner`` this module uses."""

    async def post_message(
        self, meeting_id: str, text: str, via: str | None = None
    ) -> int | None: ...

    async def post_confirmation(
        self, meeting_id: str, source_seq: int, *, accept: bool
    ) -> bool: ...


def _callback_data(meeting_id: str, seq: int, accept: bool) -> str:
    return f"c|{meeting_id}|{seq}|{'y' if accept else 'n'}"


type CoachRequest = Callable[[str], Awaitable[tuple[str, str] | None]]
"""Takes the message text. None when it is not for the coach; otherwise the text
key and its reason to answer with."""
type DecideProposal = Callable[[int, bool], Awaitable[str]]
"""Approve or reject a coach proposal; returns the text key to answer with."""


def _parse_proposal_callback(data: str) -> tuple[int, bool] | None:
    parts = data.split("|")
    if len(parts) != 3 or parts[0] != "p" or parts[2] not in ("y", "n"):
        return None
    try:
        return int(parts[1]), parts[2] == "y"
    except ValueError:
        return None


def _parse_callback(data: str) -> tuple[str, int, bool] | None:
    parts = data.split("|")
    if len(parts) != 4 or parts[0] != "c" or parts[3] not in ("y", "n"):
        return None
    try:
        return parts[1], int(parts[2]), parts[3] == "y"
    except ValueError:
        return None


class TelegramListener:
    def __init__(
        self,
        *,
        api: TelegramClient,
        runner: Runner,
        store: MeetingStore,
        events: EventLog,
        settings: Callable[[], TelegramInbound],
        prefs: NotifyPrefs,
        clock: Clock,
        role_names: Callable[[], Mapping[str, str]],
        owner_chat_id: str,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        quiet_s: float = QUIET_S,
        coach: CoachRequest | None = None,
        decide: DecideProposal | None = None,
    ) -> None:
        self._coach = coach
        self._decide = decide
        self._api = api
        self._runner = runner
        self._store = store
        self._events = events
        self._settings = settings
        self._prefs = prefs
        self._clock = clock
        self._role_names = role_names
        self._owner = owner_chat_id
        self._sleep = sleep
        self._quiet_s = quiet_s
        self._taken: deque[datetime] = deque()
        self._tasks: set[asyncio.Task[None]] = set()
        self.strangers = 0
        """Messages ignored because they were not from the owner."""

    def _say(self, key: str, **values: object) -> str:
        return tg_text(key, **values)

    # --- the loop ---------------------------------------------------------------

    async def run(self) -> None:
        """Poll until cancelled. Never raises anything but ``CancelledError``."""
        delay = _BACKOFF_START_S
        while True:
            settings = self._settings()
            if not settings.enabled:
                await self._sleep(5)
                continue
            try:
                await self.poll_once(settings)
                delay = _BACKOFF_START_S
            except Exception as error:
                # The text of an httpx error names the URL, which holds the token.
                logger.warning("telegram poll failed: %s", type(error).__name__)
                await self._sleep(delay)
                delay = min(delay * 2, _BACKOFF_MAX_S)

    async def wait_idle(self) -> None:
        """Wait for the messages being handled to finish (tests, shutdown)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def poll_once(self, settings: TelegramInbound | None = None) -> int:
        """One long poll; handles what came and returns how many updates."""
        settings = settings or self._settings()
        stored = await self._store.telegram_state(OFFSET_KEY)
        offset = int(stored) if stored is not None else None
        updates = await self._api.get_updates(offset, settings.poll_timeout_s)
        for update in updates:
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                # Saved before handling: a crash mid-message never replays it.
                await self._store.set_telegram_state(OFFSET_KEY, str(update_id + 1))
            try:
                await self.handle(update, settings)
            except Exception:
                logger.exception("could not handle a telegram update")
        return len(updates)

    # --- one update -----------------------------------------------------------------

    def _is_owner(self, chat: Any, sender: Any) -> bool:
        if not isinstance(chat, dict) or not isinstance(sender, dict):
            return False
        chat_id = chat.get("id")  # pyright: ignore[reportUnknownMemberType]
        sender_id = sender.get("id")  # pyright: ignore[reportUnknownMemberType]
        return (
            chat.get("type") == "private"  # pyright: ignore[reportUnknownMemberType]
            and str(chat_id) == self._owner
            and str(sender_id) == self._owner
        )

    def _stranger(self, chat: Any) -> None:
        self.strangers += 1
        tail = ""
        if isinstance(chat, dict):
            tail = str(chat.get("id", ""))[-4:]  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        logger.warning("telegram: ignored a message from a chat ending %s", tail)

    async def handle(self, update: dict[str, Any], settings: TelegramInbound) -> None:
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            await self._handle_callback(callback)  # pyright: ignore[reportUnknownArgumentType]
            return
        message = update.get("message")
        if not isinstance(message, dict):
            return
        if not self._is_owner(message.get("chat"), message.get("from")):  # pyright: ignore[reportUnknownMemberType]
            self._stranger(message.get("chat"))  # pyright: ignore[reportUnknownMemberType]
            return
        text = message.get("text")  # pyright: ignore[reportUnknownMemberType]
        message_id = message.get("message_id")  # pyright: ignore[reportUnknownMemberType]
        if not isinstance(text, str) or not text.strip():
            return
        if not isinstance(message_id, int):
            return
        if not self._allow(settings):
            await self._reply(message_id, self._say("busy"))
            return
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT]
            await self._reply(message_id, self._say("too_long", n=MAX_TEXT))
        if self._coach is not None:
            outcome = await self._ask_coach(text.strip())
            if outcome is not None:
                key, why = outcome
                await self._reply(message_id, self._say(key, why=why))
                return
        replied = message.get("reply_to_message")  # pyright: ignore[reportUnknownMemberType]
        reply_to = (
            replied.get("message_id")  # pyright: ignore[reportUnknownMemberType]
            if isinstance(replied, dict)
            else None
        )
        meeting_id = await self._meeting_for(
            reply_to if isinstance(reply_to, int) else None, settings
        )
        if meeting_id is None:
            await self._reply(message_id, self._say("no_meeting"))
            return
        task = asyncio.create_task(
            self._converse(meeting_id, text.strip(), message_id, settings)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _ask_coach(self, text: str) -> tuple[str, str] | None:
        """``@coach ...`` goes to the coach, in or out of a meeting."""
        if self._coach is None:
            return None
        try:
            return await self._coach(text)
        except Exception as error:
            logger.warning("telegram: coach request failed: %s", type(error).__name__)
            return ("coach_unavailable", "error")

    def _allow(self, settings: TelegramInbound) -> bool:
        """The hourly cap; a refused message does not count against it."""
        now = self._clock.now()
        while self._taken and self._taken[0] <= now - timedelta(hours=1):  # pyright: ignore[reportOperatorIssue]
            self._taken.popleft()
        if len(self._taken) >= settings.max_per_hour:
            return False
        self._taken.append(now)
        return True

    # --- which meeting ----------------------------------------------------------------

    async def _meeting_for(
        self, reply_to: int | None, settings: TelegramInbound
    ) -> str | None:
        if reply_to is not None:
            found = await self._store.meeting_for_push_message(reply_to)
            if found is not None and await self._store.get_meeting(found) is not None:
                return found
        running = await self._store.list_meetings(limit=1, status=MeetingStatus.RUNNING)
        if running:
            return running[0].meeting_id
        newest = await self._store.list_meetings(limit=1)
        if newest and self._recent(newest[0], settings):
            return newest[0].meeting_id
        return None

    def _recent(self, record: MeetingRecord, settings: TelegramInbound) -> bool:
        moment = record.ended_at or record.started_at
        return self._clock.now() - moment <= timedelta(hours=settings.window_hours)

    # --- talking to the meeting and back -----------------------------------

    async def _converse(
        self,
        meeting_id: str,
        text: str,
        message_id: int,
        settings: TelegramInbound,
    ) -> None:
        """Hand the message over, then relay what answers it. Never raises."""
        collector: asyncio.Task[None] | None = None
        subscription = self._events.subscribe()
        answers: asyncio.Queue[Event] = asyncio.Queue()
        try:
            seq = await self._runner.post_message(meeting_id, text, via="telegram")

            async def collect() -> None:
                async for event in subscription:
                    if event.meeting_id == meeting_id and event.parent_seq == seq:
                        answers.put_nowait(event)

            collector = asyncio.create_task(collect())
            await self._relay(answers, meeting_id, message_id, settings)
        except asyncio.CancelledError:
            raise
        except KeyError:
            await self._reply(message_id, self._say("no_meeting"))
        except Exception:
            logger.exception("telegram message for %s failed", meeting_id)
            await self._reply(message_id, self._say("failed"))
        finally:
            subscription.close()
            if collector is not None:
                collector.cancel()

    async def _relay(
        self,
        answers: "asyncio.Queue[Event]",
        meeting_id: str,
        message_id: int,
        settings: TelegramInbound,
    ) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + settings.reply_timeout_s
        gave = False
        while True:
            remaining = end - loop.time()
            wait = min(self._quiet_s, remaining) if gave else remaining
            if wait <= 0:
                break
            try:
                event = await asyncio.wait_for(answers.get(), wait)
            except TimeoutError:
                break
            if await self._send_event(event, meeting_id, message_id):
                gave = True
        if not gave:
            await self._reply(message_id, self._say("working"))

    async def _send_event(self, event: Event, meeting_id: str, message_id: int) -> bool:
        """Say one answer; False when the event is not something to tell."""
        content = event.content
        if event.type is EventType.SPEECH:
            text = scrub_account_talk(str(content.get("text", "")))
            if not text:
                return False
            name = self._role_names().get(event.sender, event.sender)
            await self._reply(message_id, self._say("answer", name=name, text=text))
            return True
        if event.type is EventType.ERROR:
            await self._reply(
                message_id,
                self._say("error", text=clip(str(content.get("message", "")), 300)),
            )
            return True
        if event.type is EventType.MODIFICATION:
            return await self._send_modification(event, meeting_id, message_id)
        return False

    def _field(self, name: str) -> str:
        try:
            return self._say(f"field_{name}")
        except KeyError:
            return name

    async def _send_modification(
        self, event: Event, meeting_id: str, message_id: int
    ) -> bool:
        content = event.content
        applied = content.get("applied")
        proposed = content.get("proposed")
        if content.get("cancelled_queued") and isinstance(applied, dict):
            symbol = str(applied.get("symbol", event.symbol or ""))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            await self._reply(message_id, self._say("cancelled_queued", symbol=symbol))
            return True
        change = proposed if isinstance(proposed, dict) else applied
        if not isinstance(change, dict):
            return False
        values: dict[str, object] = {
            "symbol": str(change.get("symbol", event.symbol or "")),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            "field": self._field(str(change.get("field", ""))),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
            "value": clip(str(change.get("value", "")), 30),  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        }
        if isinstance(applied, dict):
            await self._reply(message_id, self._say("applied", **values))
            return True
        yes = _callback_data(meeting_id, event.seq, True)
        no = _callback_data(meeting_id, event.seq, False)
        buttons = None
        if max(len(yes.encode()), len(no.encode())) <= _CALLBACK_MAX_BYTES:
            buttons = [
                (self._say("yes"), yes),
                (self._say("no"), no),
            ]
        await self._reply(message_id, self._say("propose", **values), buttons)
        return True

    async def _handle_callback(self, callback: dict[str, Any]) -> None:
        callback_id = callback.get("id")
        message = callback.get("message")
        chat = message.get("chat") if isinstance(message, dict) else None  # pyright: ignore[reportUnknownMemberType]
        if not self._is_owner(chat, callback.get("from")):
            self._stranger(chat)
            return
        if not isinstance(callback_id, str):
            return
        data = str(callback.get("data", ""))
        proposal = _parse_proposal_callback(data)
        if proposal is not None:
            await self._decide_proposal(callback_id, *proposal)
            return
        parsed = _parse_callback(data)
        if parsed is None:
            await self._answer(callback_id, self._say("stale_button"))
            return
        meeting_id, seq, accept = parsed
        taken = await self._runner.post_confirmation(meeting_id, seq, accept=accept)
        await self._answer(
            callback_id,
            self._say(("confirmed" if accept else "dismissed") if taken else "expired"),
        )

    async def _decide_proposal(
        self, callback_id: str, proposal_id: int, accepting: bool
    ) -> None:
        if self._decide is None:
            await self._answer(callback_id, self._say("stale_button"))
            return
        try:
            key = await self._decide(proposal_id, accepting)
        except Exception as error:
            logger.warning(
                "telegram: proposal decision failed: %s", type(error).__name__
            )
            key = "not_applied"
        await self._answer(callback_id, self._say(key))

    # --- sending, never raising ---------------------------------------------

    async def _reply(
        self,
        message_id: int,
        text: str,
        buttons: list[tuple[str, str]] | None = None,
    ) -> None:
        try:
            await self._api.send_text(
                clip(text, REPLY_LIMIT), reply_to=message_id, buttons=buttons
            )
        except Exception as error:
            logger.warning("telegram reply failed: %s", type(error).__name__)

    async def _answer(self, callback_id: str, text: str) -> None:
        try:
            await self._api.answer_callback(callback_id, text)
        except Exception as error:
            logger.warning("telegram callback answer failed: %s", type(error).__name__)
