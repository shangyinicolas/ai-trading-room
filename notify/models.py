"""What a push notification may say.

A notice carries only the symbol, side, quantity, price and event type. It has
no field for account numbers, equity or cash, and refuses unknown fields. The
free-text ``detail`` is the one way totals could slip in, so senders fill it with
fixed text or reject codes, never risk messages or model output.
"""

import html
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class NoticeKind(StrEnum):
    FILL = "fill"
    REJECTED = "rejected"
    HALT = "halt"
    GUARD_ACTION = "guard-action"
    CONNECTION_LOST = "connection-lost"
    CONNECTION_RESTORED = "connection-restored"
    BUDGET = "budget"
    MISSED = "missed"
    STOP_FILE = "stop-file"
    PROVIDER_PAUSED = "provider-paused"
    QUIET = "quiet"
    NEWS = "news"
    MEETING = "meeting"


class Notice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: NoticeKind
    title: str
    symbol: str | None = None
    side: str | None = None
    qty: Decimal | None = None
    price_usd: Decimal | None = None
    detail: str = ""

    def text(self) -> str:
        """The message body: event type, then the trade facts, then detail."""
        parts = [f"[{self.kind}]"]
        if self.symbol:
            parts.append(self.symbol)
        if self.side and self.qty is not None:
            parts.append(f"{self.side} {self.qty}")
        if self.price_usd is not None:
            parts.append(f"@ {self.price_usd} USD")
        line = " ".join(parts)
        return f"{line}\n{self.detail}" if self.detail else line


TELEGRAM_SAFE_CHARS = 3500
"""Telegram refuses a message over 4096 characters (counted in UTF-16 units
after parsing). Rich messages are trimmed to this, well under the limit."""
_LINE_LIMIT = 400
TITLE_LIMIT = 100
"""PushPlus titles are at most 100 characters."""


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def clip(text: str, limit: int) -> str:
    """``text`` cut to at most ``limit`` characters, with an ellipsis if cut."""
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)].rstrip() + "\u2026"


def _web(url: str) -> bool:
    """Only http(s) addresses become links; anything else is not shown."""
    return url.startswith(("http://", "https://")) and not any(c.isspace() for c in url)


def _escape(text: str) -> str:
    return html.escape(text, quote=False)


class Section(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    heading: str
    lines: tuple[str, ...]


class RichMessage(BaseModel):
    """A push written like a person explaining: a headline, a source line, then
    titled sections. It can be rendered as plain text (PushPlus, and the
    fallback when Telegram rejects the formatting) or as Telegram HTML in which
    every dynamic piece of text is escaped. Like Notice it has no field for
    account numbers, equity or cash; senders put in only what the message may
    say."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: NoticeKind
    emoji: str
    headline: str
    subline: str = ""
    status: str = ""
    """One coloured line under the source line (a circle and a few words), so
    the state of the message reads at a glance."""
    status_note: tuple[str, ...] = ()
    """Plain lines right under the status."""
    facts: tuple[tuple[str, str], ...] = ()
    """Labelled one-liners right under the status (``label: value``), such as the
    tickers a message is about."""
    link: tuple[str, str] | None = None
    """(label, url): a clickable label in Telegram, so a long address never fills
    the screen. Plain-text channels show the address on a last line; it is the
    first thing dropped when the message is too long."""
    sections: tuple[Section, ...] = ()

    def _fitted(self) -> "RichMessage":
        """The message with every line capped, and trailing lines dropped until
        it fits under the Telegram limit; the headline is never dropped."""
        sections = [
            Section(
                heading=clip(s.heading, _LINE_LIMIT),
                lines=tuple(clip(line, _LINE_LIMIT) for line in s.lines),
            )
            for s in self.sections
            if s.lines
        ]
        message = self.model_copy(
            update={
                "headline": clip(self.headline, _LINE_LIMIT),
                "subline": clip(self.subline, _LINE_LIMIT),
                "status": clip(self.status, _LINE_LIMIT),
                "status_note": tuple(clip(n, _LINE_LIMIT) for n in self.status_note),
                "facts": tuple(
                    (clip(k, _LINE_LIMIT), clip(v, _LINE_LIMIT)) for k, v in self.facts
                ),
                "link": self.link if self.link and _web(self.link[1]) else None,
                "sections": tuple(sections),
            }
        )
        if _units(message._plain()) > TELEGRAM_SAFE_CHARS and message.link:
            message = message.model_copy(update={"link": None})
        while _units(message._plain()) > TELEGRAM_SAFE_CHARS and sections:
            last = sections[-1]
            if len(last.lines) > 1:
                sections[-1] = Section(heading=last.heading, lines=last.lines[:-1])
            else:
                sections.pop()
            message = message.model_copy(update={"sections": tuple(sections)})
        if _units(message._plain()) > TELEGRAM_SAFE_CHARS:
            message = message.model_copy(
                update={
                    "headline": clip(message.headline, 200),
                    "subline": "",
                    "status_note": (),
                }
            )
        return message

    def _plain(self) -> str:
        parts = [f"{self.emoji} {self.headline}"]
        if self.subline:
            parts.append(self.subline)
        if self.status:
            parts.append("")
            parts.append(self.status)
            parts.extend(self.status_note)
        parts.extend(f"{k}: {v}" for k, v in self.facts)
        for section in self.sections:
            parts.append("")
            parts.append(section.heading)
            parts.extend(section.lines)
        if self.link:
            parts.append("")
            parts.append(f"{self.link[0]}: {self.link[1]}")
        return "\n".join(parts)

    @property
    def title(self) -> str:
        """The plain headline, for channels that have a separate title."""
        fitted = self._fitted()
        return clip(f"{fitted.emoji} {fitted.headline}", TITLE_LIMIT)

    def body(self) -> str:
        """Plain text after the title: the source line and the sections, led by
        the full headline when the title had to be cut."""
        fitted = self._fitted()
        rest = fitted._plain().split("\n", 1)[1] if fitted._has_body() else ""
        full = f"{fitted.emoji} {fitted.headline}"
        if len(full) > TITLE_LIMIT:
            return f"{full}\n{rest}" if rest else full
        return rest

    def _has_body(self) -> bool:
        return bool(
            self.subline or self.status or self.facts or self.sections or self.link
        )

    def plain(self) -> str:
        return self._fitted()._plain()

    def html(self) -> str:
        """Telegram HTML (parse_mode HTML): bold headline, italic source line,
        bold section headings; all text escaped."""
        fitted = self._fitted()
        parts = [f"<b>{_escape(fitted.emoji)} {_escape(fitted.headline)}</b>"]
        if fitted.subline:
            parts.append(f"<i>{_escape(fitted.subline)}</i>")
        if fitted.status:
            parts.append("")
            parts.append(f"<b>{_escape(fitted.status)}</b>")
            parts.extend(_escape(note) for note in fitted.status_note)
        parts.extend(f"<b>{_escape(k)}:</b> {_escape(v)}" for k, v in fitted.facts)
        for section in fitted.sections:
            parts.append("")
            parts.append(f"<b>{_escape(section.heading)}</b>")
            parts.extend(_escape(line) for line in section.lines)
        if fitted.link:
            label, url = fitted.link
            parts.append("")
            parts.append(
                f'<a href="{html.escape(url, quote=True)}">{_escape(label)}</a>'
            )
        return "\n".join(parts)
