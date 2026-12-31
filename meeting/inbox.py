"""The user's messages to one meeting, waiting for the next checkpoint."""

import asyncio
import re

from pydantic import BaseModel

_MENTION = re.compile(r"^\s*@([\w.-]+)\s*(.*)$", re.DOTALL)


class ChangeConfirmation(BaseModel):
    """The user's answer to a change that waits for confirmation."""

    source_seq: int
    """Sequence number of the message the change came from."""
    accept: bool


class UserMessage(BaseModel):
    text: str
    mention: str | None = None
    """The role named with a leading ``@``, as typed (resolved later)."""
    seq: int | None = None
    """Sequence number of its USER_MESSAGE event, once recorded."""
    confirm: ChangeConfirmation | None = None
    """Set when the message is a click on Confirm or Dismiss, not typed text."""
    via: str | None = None
    """Where it came from when not the web page (``telegram``)."""

    @classmethod
    def parse(cls, raw: str) -> "UserMessage":
        match = _MENTION.match(raw)
        if match is None:
            return cls(text=raw.strip())
        return cls(text=match.group(2).strip() or raw.strip(), mention=match.group(1))


class Inbox:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[UserMessage] = asyncio.Queue()

    def put(self, message: UserMessage) -> None:
        self._queue.put_nowait(message)

    def drain(self) -> list[UserMessage]:
        messages: list[UserMessage] = []
        while not self._queue.empty():
            messages.append(self._queue.get_nowait())
        return messages

    async def wait(self, timeout_s: float) -> UserMessage | None:
        """The next message, or None if none arrives within ``timeout_s``."""
        try:
            async with asyncio.timeout(timeout_s):
                return await self._queue.get()
        except TimeoutError:
            return None
