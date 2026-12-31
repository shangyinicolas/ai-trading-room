"""Each role's part of a finished meeting, for the push (Telegram reply design 5).

Built from stored events and the stored conclusion, with no model call: a role's
line is its own last words, cut short at push time. A role that spoke is "ok" (or
"backup" when a backup model answered for it); a role the conclusion lists as
absent and that never spoke is "absent".
"""

import re
from collections.abc import Collection, Iterable, Mapping

from meeting.conclusion import Conclusion
from meeting.events import SYSTEM, USER, Event, EventType
from notify.render import RoleLine

# The manager's summary and the execution stage's order facts already have their
# own sections of the message.
_NOT_LISTED = frozenset({"manager", "execution", SYSTEM, USER})


_ACCOUNT_TALK = re.compile(
    r"\b(?:cash(?! flow)|equity(?! market| research)|buying power|net liquidation|"
    r"net worth|portfolio value|account)\b",
    re.IGNORECASE,
)
_SENTENCES = re.compile(r"(?<=[!?])|(?<=\.)(?=\s)")


_FENCE = re.compile(r"^\s*`{3,}[\w-]*\s*$", re.MULTILINE)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)


def plain_text(text: str) -> str:
    """``text`` without the markdown a model tends to write (code fences, bold,
    headings). The push is HTML or plain text, so the marks would show as they
    are; the words inside them stay."""
    text = _HEADING.sub("", _FENCE.sub("", text))
    return text.replace("**", "").replace("__", "").replace("`", "")


def scrub_account_talk(text: str) -> str:
    """``text`` without any sentence that talks about the account (cash, equity,
    buying power). A push or a Telegram reply never carries account figures
    (privacy rule); a role that saw them might repeat them, and code
    cannot tell a figure from a price, so the whole sentence goes."""
    kept = [p.strip() for p in _SENTENCES.split(text) if not _ACCOUNT_TALK.search(p)]
    return " ".join(p for p in kept if p)


def build_role_lines(
    events: Iterable[Event],
    conclusion: Conclusion,
    names: Mapping[str, str],
    *,
    skip: Collection[str] = (),
) -> list[RoleLine]:
    """One entry per role that spoke or was absent, in the order they first
    appeared. ``skip`` adds ids to leave out (the reflection coach)."""
    hidden = _NOT_LISTED | set(skip)
    last_words: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for event in events:
        if event.sender in hidden:
            continue
        if event.type is EventType.SPEECH:
            text = event.content.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            last_words[event.sender] = (
                event.symbol or "",
                scrub_account_talk(plain_text(text)),
            )
        elif event.type is not EventType.ABSENCE:
            continue
        if event.sender not in order:
            order.append(event.sender)
    absent = {a.role: a.code for a in conclusion.absences if a.role not in hidden}
    missed: dict[str, list[str]] = {}
    for a in conclusion.absences:
        if a.symbol and a.symbol not in missed.setdefault(a.role, []):
            missed[a.role].append(a.symbol)
    for role in absent:
        if role not in order:
            order.append(role)
    backed = {s.role for s in conclusion.switches}
    lines: list[RoleLine] = []
    for role in order:
        name = names.get(role, "")
        if role in last_words:
            state = "backup" if role in backed else "ok"
            symbol, text = last_words[role]
            lines.append(
                RoleLine(
                    role,
                    name,
                    state,
                    text=text,
                    symbol=symbol,
                    missing=tuple(missed.get(role, ())),
                )
            )
        else:
            lines.append(RoleLine(role, name, "absent", code=absent.get(role, "")))
    return lines
