"""Parsers for the feeds the sources read: RSS, Atom, JSON and iCalendar.

XML goes through defusedxml with DTDs refused (no entity expansion, no external
entities). A parser never raises on one bad entry: it skips it, so one garbled
item cannot hide the rest of a feed.
"""

import html
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree.ElementTree import Element, ParseError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from defusedxml import ElementTree as SafeXml
from defusedxml.common import DefusedXmlException

from core.clock import NEW_YORK

logger = logging.getLogger(__name__)

_TAGS = re.compile(r"<[^>]*>")
_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class FeedError(Exception):
    """The whole payload was unusable (bad XML, not JSON, wrong shape)."""


def clean_text(text: str | None, limit: int) -> str:
    """Plain one-line text: tags and control characters gone, spaces collapsed,
    cut at ``limit`` characters. Newlines go too, so feed text cannot fake the
    layout of a prompt."""
    if not text:
        return ""
    plain = html.unescape(_TAGS.sub(" ", text))
    plain = _SPACES.sub(" ", _CONTROL.sub(" ", plain)).strip()
    return plain if len(plain) <= limit else plain[: limit - 3].rstrip() + "..."


@dataclass(frozen=True)
class Entry:
    """One feed entry before it becomes a NewsItem."""

    native_id: str
    title: str
    summary: str
    link: str | None
    published_at: datetime | None


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def parse_http_date(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return _aware(parsedate_to_datetime(text.strip()))
    except (TypeError, ValueError):
        return None


def parse_iso_datetime(text: str | None) -> datetime | None:
    if not text:
        return None
    try:
        return _aware(datetime.fromisoformat(text.strip().replace("Z", "+00:00")))
    except ValueError:
        return None


def _root(body: bytes) -> Element:
    try:
        return SafeXml.fromstring(body, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError) as error:
        raise FeedError(f"bad XML: {type(error).__name__}") from error


def _text(element: Element, name: str) -> str:
    found = element.find(name)
    return (found.text or "").strip() if found is not None else ""


def parse_rss(
    body: bytes, *, title_limit: int = 300, summary_limit: int = 600
) -> list[Entry]:
    """RSS 2.0 ``item`` entries."""
    root = _root(body)
    entries: list[Entry] = []
    for item in root.iter("item"):
        title = clean_text(_text(item, "title"), title_limit)
        link = _text(item, "link") or None
        guid = _text(item, "guid") or link or title
        if not title or not guid:
            continue
        entries.append(
            Entry(
                native_id=guid,
                title=title,
                summary=clean_text(_text(item, "description"), summary_limit),
                link=link,
                published_at=parse_http_date(_text(item, "pubDate")),
            )
        )
    return entries


_ATOM = "{http://www.w3.org/2005/Atom}"


def parse_atom(
    body: bytes, *, title_limit: int = 300, summary_limit: int = 600
) -> list[Entry]:
    """Atom ``entry`` elements (the SEC current-filings feed)."""
    root = _root(body)
    entries: list[Entry] = []
    for entry in root.iter(f"{_ATOM}entry"):
        title = clean_text(_text(entry, f"{_ATOM}title"), title_limit)
        native = _text(entry, f"{_ATOM}id") or title
        link_element = entry.find(f"{_ATOM}link")
        link = link_element.get("href") if link_element is not None else None
        if not title or not native:
            continue
        entries.append(
            Entry(
                native_id=native,
                title=title,
                summary=clean_text(_text(entry, f"{_ATOM}summary"), summary_limit),
                link=link,
                published_at=parse_iso_datetime(_text(entry, f"{_ATOM}updated")),
            )
        )
    return entries


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError) as error:
        raise FeedError("bad JSON") from error


def parse_federal_register(body: bytes, today: date, now: datetime) -> list[Entry]:
    """Federal Register ``documents.json`` results.

    The API gives a publication date, not a time. A document published today is
    stamped with ``now`` (it was seen as it appeared); an older one gets the
    start of its day in New York, so it reads as old.
    """
    data = _json(body)
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise FeedError("no results list")
    entries: list[Entry] = []
    for raw in results:
        if not isinstance(raw, dict):
            continue
        number = raw.get("document_number")
        title = clean_text(raw.get("title"), 300)
        if not isinstance(number, str) or not title:
            continue
        published: datetime | None = None
        stamp = raw.get("publication_date")
        if isinstance(stamp, str):
            try:
                day = date.fromisoformat(stamp)
            except ValueError:
                day = None
            if day is not None:
                published = (
                    now
                    if day == today
                    else datetime(day.year, day.month, day.day, tzinfo=NEW_YORK)
                )
        link = raw.get("html_url")
        entries.append(
            Entry(
                native_id=number,
                title=title,
                summary=clean_text(raw.get("abstract"), 600),
                link=link if isinstance(link, str) else None,
                published_at=published,
            )
        )
    return entries


@dataclass(frozen=True)
class AlpacaNews:
    native_id: str
    headline: str
    summary: str
    symbols: tuple[str, ...]
    source: str
    url: str | None
    created_at: datetime


def alpaca_news(raw: Any) -> AlpacaNews | None:
    """One Alpaca news object (stream message with T == "n", or REST item)."""
    if not isinstance(raw, dict):
        return None
    native = raw.get("id")
    headline = clean_text(raw.get("headline"), 300)
    created = parse_iso_datetime(raw.get("created_at"))
    if native is None or not headline or created is None:
        return None
    symbols = raw.get("symbols")
    wanted = (
        tuple(
            s.upper()
            for s in symbols
            if isinstance(s, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9.]{0,9}", s)
        )
        if isinstance(symbols, list)
        else ()
    )
    url = raw.get("url")
    return AlpacaNews(
        native_id=str(native),
        headline=headline,
        summary=clean_text(raw.get("summary"), 600),
        symbols=wanted,
        source=clean_text(raw.get("source"), 40),
        url=url if isinstance(url, str) else None,
        created_at=created,
    )


def parse_alpaca_rest(body: bytes) -> list[AlpacaNews]:
    data = _json(body)
    news = data.get("news") if isinstance(data, dict) else None
    if not isinstance(news, list):
        raise FeedError("no news list")
    return [item for raw in news if (item := alpaca_news(raw)) is not None]


@dataclass(frozen=True)
class CalendarEvent:
    uid: str
    title: str
    starts_at: datetime


_TZ_ALIASES = {
    "US-EASTERN": "America/New_York",
    "EASTERN": "America/New_York",
    "AMERICA/NEW_YORK": "America/New_York",
}


def _zone(name: str | None) -> tzinfo | None:
    if not name:
        return None
    mapped = _TZ_ALIASES.get(name.strip().upper(), name.strip())
    try:
        return ZoneInfo(mapped)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _ics_lines(body: bytes) -> list[str]:
    text = body.decode("utf-8", errors="replace").replace("\r\n", "\n")
    lines: list[str] = []
    for line in text.split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def _ics_start(params: dict[str, str], value: str) -> datetime | None:
    value = value.strip()
    try:
        if value.endswith("Z"):
            return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        zone = _zone(params.get("TZID"))
        if zone is None:
            return None  # an unknown or missing zone is skipped, never guessed
        return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zone)
    except ValueError:
        return None


def parse_ics(body: bytes) -> list[CalendarEvent]:
    """VEVENTs with a UID, a SUMMARY and a start time in a zone we know."""
    events: list[CalendarEvent] = []
    current: dict[str, tuple[dict[str, str], str]] | None = None
    for line in _ics_lines(body):
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None:
                event = _event(current)
                if event is not None:
                    events.append(event)
            current = None
        elif current is not None and ":" in line:
            head, _, value = line.partition(":")
            name, *param_parts = head.split(";")
            params = dict(p.split("=", 1) for p in param_parts if "=" in p)
            current[name.upper()] = (params, value)
    return events


def _event(fields: dict[str, tuple[dict[str, str], str]]) -> CalendarEvent | None:
    uid = fields.get("UID")
    summary = fields.get("SUMMARY")
    start = fields.get("DTSTART")
    if uid is None or summary is None or start is None:
        return None
    moment = _ics_start(*start)
    title = clean_text(summary[1].replace("\\,", ","), 200)
    if moment is None or not title:
        return None
    return CalendarEvent(uid=uid[1].strip(), title=title, starts_at=moment)


def heads_up_due(event: CalendarEvent, now: datetime, lead: timedelta) -> bool:
    return event.starts_at - lead <= now < event.starts_at
