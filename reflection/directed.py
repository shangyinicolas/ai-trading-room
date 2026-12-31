"""``@coach ...``: a message to the coach starts a reflection at once.

The coach is not in any meeting, so a message that names it never reaches a
meeting. It becomes the first task of a reflection that starts now instead of
waiting for Friday: the coach interviews the role the message concerns, then
decides lessons (they take effect at the next meeting) and proposals (changing a
prompt or a model still waits for the user's approval in the Growth page).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from meeting.config import RolesConfig
from meeting.inbox import UserMessage
from reflection.coach import ReflectionBusy, ReflectionUnavailable, Reflector

DIRECTIVE_MAX = 500
"""Longest request taken; the rest is cut."""


def _norm(text: str) -> str:
    return text.lower().replace(" ", "").replace("_", "").replace("-", "")


def coach_directive(text: str, roles: RolesConfig, coach: str) -> str | None:
    """What the user asked the coach, when ``text`` starts with ``@`` and the
    coach's id or display name; None when it is for someone else.

    An empty string means the coach was named with nothing to do."""
    parsed = UserMessage.parse(text)
    if parsed.mention is None:
        return None
    names = {_norm(coach)}
    if coach in roles.ids():
        names.add(_norm(roles.get(coach).display_name))
    if _norm(parsed.mention) not in names:
        return None
    return parsed.text[:DIRECTIVE_MAX] if parsed.text != text.strip() else ""


@dataclass(frozen=True)
class Outcome:
    """What to tell the user right after the request; ``key`` names the text."""

    key: str
    reason: str = ""


async def request_reflection(
    reflector: Reflector | None,
    directive: str,
    *,
    refusal: Callable[[], Awaitable[str | None]],
) -> Outcome:
    """Start a reflection for ``directive``; never raises."""
    if not directive.strip():
        return Outcome("coach_empty")
    if reflector is None:
        return Outcome("coach_unavailable", "reflection is not set up")
    over = await refusal()
    if over is not None:
        return Outcome("coach_over_budget", over)
    try:
        await reflector.start(f"user: {directive[:200]}", directive)
    except ReflectionBusy:
        return Outcome("coach_busy")
    except ReflectionUnavailable as error:
        return Outcome("coach_unavailable", str(error))
    return Outcome("coach_started")
