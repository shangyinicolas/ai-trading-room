"""The push messages written like a person explaining.

Every renderer is a pure function of real data; none invents a line.
Model-written text (a headline title, a reason, the manager's summary and next
steps) and code-computed text (times, counts, ratings, the next meeting) enter
through separate arguments so the two never mix by accident. Text is
escaped only when ``RichMessage.html`` is built.

Privacy: the news message names affected held symbols but no quantity, cost,
cash, account or profit; the conclusion shows ratings and target weights, never
dollar amounts of the account.
"""

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from core.clock import NEW_YORK, UTC
from notify.models import Notice, NoticeKind, RichMessage, Section, clip

logger = logging.getLogger(__name__)

SUMMARY_LIMIT = 300
STEP_LIMIT = 120


class WakeStatus(StrEnum):
    """What the room is doing about a news wake, as known when the push goes out."""

    STARTING = "starting"
    """The manager's check said yes and a meeting was just launched."""
    QUEUED = "queued"
    """The item waits in the briefing for the next meeting."""
    DECIDING = "deciding"
    """The manager's check has not answered yet."""
    NOTHING = "nothing"
    """No meeting and nothing queued."""


_SOURCES: dict[str, str] = {
    "fed": "Federal Reserve",
    "white_house": "White House",
    "ustr": "USTR",
    "federal_register": "Federal Register",
    "sec_edgar": "SEC filing",
    "bls": "BLS",
    "alpaca": "Alpaca news",
    "earnings_calendar": "Earnings calendar",
}

_RATINGS: dict[str, str] = {
    "buy": "Buy",
    "overweight": "Overweight",
    "hold": "Hold",
    "underweight": "Underweight",
    "sell": "Sell",
    "review": "Review",
}

_KINDS: dict[str, str] = {
    "premarket": "Pre-market meeting",
    "lite": "Lite meeting",
    "news": "News meeting",
}

_ORDERS: dict[str, str] = {
    "filled": "order filled",
    "submitted": "order placed",
    "submitting": "order placed",
    "queued": "order queued for the open",
    "none": "no order",
    "rejected": "order rejected",
    "cancelled": "order cancelled",
    "uncertain": "order unconfirmed, check by hand",
    "error": "order error",
}

_TEXT: dict[str, str] = {
    "why_woke": "Why this woke you",
    "why_heads_up": "Why you are reminded",
    "doing": "What is happening now",
    "holdings": "Touches your holdings: {symbols}.",
    "score_only": "Rated {score} out of 10, above the wake line.",
    "st_starting": "🟢 A meeting is about to start",
    "lbl_related": "Related",
    "lbl_rating": "Rating",
    "lbl_source": "Read it",
    "rating_line": "{score}/10 · {direction} · {urgency}",
    "dir_bullish": "bullish",
    "dir_bearish": "bearish",
    "dir_neutral": "neutral",
    "dir_unclear": "direction unclear",
    "urg_now": "now",
    "urg_today": "today",
    "urg_watch": "watch",
    "st_queued": "⚪ No wake · noted for the next meeting",
    "st_deciding": "🟡 Deciding whether to hold a meeting",
    "st_nothing": "⚫ No meeting was started this time",
    "st_heads_up": "🔵 A reminder only",
    "note_queued": "Important but not urgent; the next meeting will take it up.",
    "note_deciding": "If a meeting is held, its result comes as another message.",
    "note_heads_up": "No meeting will be started.",
    "why_brief": "In brief",
    "why_looking": "Why this is being looked at",
    "st_moved": "🟢 Positions adjusted",
    "st_hold": "⚪ No change",
    "st_review": "🟡 Needs review",
    "st_order_problem": "🔴 An order had a problem, please check",
    "st_incomplete": "🔴 No conclusion reached",
    "wake_count": "Wake {n} today",
    "wake_left": "{left} left",
    "scheduled": "scheduled event",
    "just_now": "just now",
    "minutes_ago": "{n} min ago",
    "hours_ago": "{n} h ago",
    "days_ago": "{n} d ago",
    "conclusion": "Meeting result: {text}",
    "no_change": "no change, keep holding",
    "to_review": "needs review: {symbols}",
    "meeting_over": "meeting over",
    "took": "took {n} min",
    "took_short": "took under 1 min",
    "one_line": "In one line",
    "symbols": "Symbols",
    "holds_group": "holding {n}: {symbols}",
    "analysed": "{n} symbols analysed",
    "absent": "Absent",
    "data_problems": "Data problems",
    "data_line": "{who}{source} {state}",
    "data_detail": " ({detail})",
    "data_stale": "stale",
    "data_missing": "missing",
    "data_src_servers": "data servers",
    "data_src_account": "account",
    "data_src_breadth": "breadth",
    "data_src_bars": "bars",
    "data_src_quote": "quote",
    "data_src_news": "news",
    "data_src_earnings": "earnings",
    "roles": "Roles",
    "tg_busy": "Too many messages this hour; try again later.",
    "tg_no_meeting": (
        "No meeting to reply to. Wait for the next one, or reply to a "
        "finished-meeting push."
    ),
    "tg_working": "Still working on it; the result will show on the web page.",
    "tg_too_long": (
        "That message was too long; only the first {n} characters were used."
    ),
    "tg_failed": "That did not go through; check the web page.",
    "tg_expired": "The meeting has ended, so that change did not take effect.",
    "tg_confirmed": "Confirmed.",
    "tg_dismissed": "Dismissed.",
    "tg_stale_button": "That button is no longer valid.",
    "tg_answer": "{name}: {text}",
    "tg_error": "⚠️ {text}",
    "tg_propose": "Proposed: change {symbol} {field} to {value}. Confirm?",
    "tg_applied": "Changed {symbol} {field} to {value}.",
    "tg_cancelled_queued": "Cancelled the queued {symbol} order.",
    "tg_yes": "Confirm",
    "tg_no": "Dismiss",
    "tg_field_rating": "rating",
    "tg_field_target_weight": "target weight",
    "tg_field_cancel": "order",
    "role_private": "(about the account; see the web page)",
    "tg_coach_started": (
        "The coach has it and is starting now. It takes a few minutes; the result "
        "will be pushed to you and shown on the Growth page."
    ),
    "tg_coach_busy": "The coach is busy with another reflection; try again after it.",
    "tg_coach_unavailable": "The coach cannot run right now: {why}",
    "tg_coach_over_budget": "{why}",
    "tg_coach_empty": (
        "Say what the coach should change, e.g. @coach make trader less aggressive."
    ),
    "tg_approve_yes": "Approve",
    "tg_approve_no": "Reject",
    "tg_approved": "Approved.",
    "tg_rejected": "Rejected.",
    "tg_decided": "That proposal was already handled (maybe on the web page).",
    "tg_stale_proposal": (
        "You changed it after the proposal was written, so it is out of date and "
        "was not applied."
    ),
    "tg_not_applied": "Not applied; see the Growth page.",
    "coach_done": "The coach is done: {headline}",
    "coach_failed": "The coach did not finish; see the Growth page.",
    "coach_sub": "Reflection you asked for",
    "coach_summary": "Summary",
    "coach_lessons": "Lessons",
    "coach_lessons_line": "{n} lesson change(s), in force from the next meeting.",
    "coach_pending": "Waiting for you",
    "coach_pending_line": (
        "{n} proposal(s), each below with Approve and Reject buttons, or use the "
        "Growth page."
    ),
    "coach_pending_web": "{n} proposal(s); approve them on the Growth page.",
    "coach_nothing": "Nothing for you to approve.",
    "prop_prompt": (
        "Rewrite the prompt of {role}\nWhy: {reason}\n"
        "Length {old} -> {new} characters\n{diff}"
    ),
    "prop_model": "Change the model of {role}: {old} -> {new}\nWhy: {reason}",
    "prop_add_role": (
        "New analyst {name} ({role})\nAbout: {desc}\nModel: {model}\nWhy: {reason}"
    ),
    "prop_remove_role": "Remove analyst {role}\nWhy: {reason}",
    "prop_lesson": "A lesson for {role}:\n{text}\nWhy: {reason}",
    "role_line": "{dot} @{role}{name}: {text}",
    "role_absent": "absent, {why}",
    "role_backup": " (backup model)",
    "role_missing": " (absent on {symbols})",
    "role_hint": "Reply to this message to ask, or name a role with @role.",
    "switched": "Backup model used",
    "switched_line": "{who} ran on {model}",
    "absent_line": "{who}: {why}",
    "absent_tried": " (failed after {n} tries)",
    "why_timeout": "timed out",
    "why_rate_limit": "was rate limited",
    "why_overloaded": "hit a server error or overload",
    "why_connection": "could not reach the model service",
    "why_bad_answer": "gave an empty or unusable answer",
    "why_auth": "key rejected or missing",
    "why_quota": "ran out of balance",
    "why_provider_paused": "provider paused after repeated failures",
    "why_no_data": "had no usable data source",
    "why_unknown": "failed for an unknown reason",
    "fix_timeout": "If it keeps timing out, check the network or the timeout.",
    "fix_rate_limit": "Wait a little before the next one, or run fewer at once.",
    "fix_overloaded": "Usually the provider's side; it tends to clear soon.",
    "fix_connection": "Check this machine's network.",
    "fix_bad_answer": "If it repeats, look at that role's prompt or model.",
    "fix_auth": "Check the provider's key in .env.",
    "fix_quota": "Top up at the provider's console.",
    "fix_provider_paused": "It retests by itself in a few minutes; nothing to do.",
    "fix_no_data": "Check the data source is on and the role has data tools.",
    "fix_unknown": "See the meeting record and the logs for the error.",
    "alert_auth": "{provider}'s key was rejected or is not set",
    "alert_quota": "{provider} is out of balance",
    "alert_auth_do": "Check this provider's key in .env.",
    "alert_quota_do": (
        "Top up at the provider's console; the next meeting recovers by itself."
    ),
    "alert_effect": (
        "Roles on this provider will be absent; meetings still run without their view."
    ),
    "alert_problem": "Problem",
    "alert_todo": "What to do",
    "next": "Next",
    "next_meeting": "Next scheduled meeting: {when}",
    "next_release": "Next key data: {when} {title}",
    "queued_orders": "Queued orders go out at the open: {symbols}",
    "target": "target weight {pct}%",
    "incomplete": "Meeting did not finish",
    "timeout": "The meeting hit its time limit; symbols not handled stay on hold.",
    "failed": "The meeting stopped on an error and reached no conclusion.",
    "interrupted": "Interrupted too long ago and dropped; no conclusion.",
    "check_record": "Check the web page record for any orders already sent.",
    "utc": "UTC",
    "ny": "New York",
    "date": "{m} {d}, {hm}",
    "sep": ", ",
}

_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def source_name(source: str) -> str:
    return _SOURCES.get(source, source)


def rating_word(rating: str) -> str:
    return _RATINGS.get(rating, rating)


def kind_name(kind: str) -> str:
    return _KINDS.get(kind, kind)


def ago_text(published_at: datetime, now: datetime) -> str:
    seconds = max(0, int((now - published_at).total_seconds()))
    t = _TEXT
    if seconds < 90:
        return t["just_now"]
    if seconds < 3600:
        return t["minutes_ago"].format(n=seconds // 60)
    if seconds < 86400:
        return t["hours_ago"].format(n=seconds // 3600)
    return t["days_ago"].format(n=seconds // 86400)


def when_text(moment: datetime) -> str:
    """A time as New York time (the market's clock) with UTC in brackets."""
    t = _TEXT

    def part(local: datetime) -> str:
        month = _MONTHS[local.month - 1]
        return t["date"].format(
            m=month, d=local.day, hm=f"{local.hour}:{local.minute:02d}"
        )

    ny, utc = moment.astimezone(NEW_YORK), moment.astimezone(UTC)
    return f"{part(ny)} {t['ny']} ({t['utc']} {part(utc)})"


def clip_sentences(text: str, limit: int, *, stretch: float = 1.0) -> str:
    """Whitespace collapsed, and cut at a sentence end if there is one in the
    second half of ``limit``, else at a clause or word break, else hard. With
    ``stretch`` above 1 a first sentence that runs past ``limit`` is finished,
    if it ends within ``limit * stretch``, instead of cut in the middle."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    window = flat[:limit]
    ends = [m.end() for m in re.finditer(r"[!?]|\.(?=\s|$)", window)]
    if ends and ends[-1] >= limit * 0.4:
        return window[: ends[-1]].rstrip()
    if stretch > 1:
        wide = flat[: int(limit * stretch)]
        found = [
            m.end()
            for m in re.finditer(r"[!?]|\.(?=\s|$)", wide)
            if m.end() >= limit * 0.4
        ]
        if found:
            return wide[: found[0]].rstrip()
    breaks = [m.end() for m in re.finditer(r"[;,]|\s", window)]
    if breaks and breaks[-1] >= limit * 0.4:
        return window[: breaks[-1]].rstrip(" ,;") + "…"
    return clip(flat, limit)


def _held_line(held: Sequence[str]) -> list[str]:
    if not held:
        return []
    t = _TEXT
    return [t["holdings"].format(symbols=t["sep"].join(held))]


def render_news_wake(
    *,
    headline: str,
    source: str,
    published_at: datetime,
    now: datetime,
    reason: str,
    score: int,
    held_affected: Sequence[str],
    status: WakeStatus,
    wakes_today: int | None,
    max_per_day: int | None,
    heads_up: bool = False,
    tickers: Sequence[str] = (),
    direction: str | None = None,
    urgency: str | None = None,
    url: str | None = None,
) -> RichMessage:
    """The message for an item that woke the room, or (``heads_up``) a scheduled
    calendar event announced ahead of time."""
    t = _TEXT
    why = [reason.strip()] if reason.strip() else []
    why += _held_line(held_affected)
    if not why:
        why = [t["score_only"].format(score=score)]
    sub = f"{source_name(source)} · {ago_text(published_at, now)}"
    note: list[str] = []
    if heads_up:
        emoji, status_text, heading = "🗓", t["st_heads_up"], t["why_heads_up"]
        note = [t["note_heads_up"]]
        sub = f"{source_name(source)} · {t['scheduled']}"
    elif status is WakeStatus.STARTING:
        emoji, status_text, heading = "🚨", t["st_starting"], t["why_woke"]
        if wakes_today is not None and max_per_day is not None:
            left = max(0, max_per_day - wakes_today)
            note = [
                f"{t['wake_count'].format(n=wakes_today)} · "
                f"{t['wake_left'].format(left=left)}"
            ]
    elif status is WakeStatus.QUEUED:
        emoji, status_text, heading = "📋", t["st_queued"], t["why_brief"]
        note = [t["note_queued"]]
    elif status is WakeStatus.DECIDING:
        emoji, status_text, heading = "⏳", t["st_deciding"], t["why_looking"]
        note = [t["note_deciding"]]
    else:
        emoji, status_text, heading = "📰", t["st_nothing"], t["why_brief"]
    facts: list[tuple[str, str]] = []
    if tickers:
        facts.append((t["lbl_related"], " ".join(list(tickers)[:8])))
    if direction is not None and urgency is not None:
        facts.append(
            (
                t["lbl_rating"],
                t["rating_line"].format(
                    score=score,
                    direction=t.get(f"dir_{direction}", direction),
                    urgency=t.get(f"urg_{urgency}", urgency),
                ),
            )
        )
    return RichMessage(
        kind=NoticeKind.NEWS,
        emoji=emoji,
        headline=headline,
        subline=sub,
        status=status_text,
        status_note=tuple(note),
        facts=tuple(facts),
        link=(t["lbl_source"], url) if url else None,
        sections=(Section(heading=heading, lines=tuple(why)),),
    )


@dataclass(frozen=True)
class SymbolLine:
    """One symbol's final decision and what happened to its order, as recorded."""

    symbol: str
    rating: str | None
    target_weight: str | None
    """The decision's fraction of equity as a decimal string, e.g. "0.12"."""
    order_status: str | None


_HOLDISH = frozenset({"hold", "review"})


def _pct(weight: str | None) -> str | None:
    try:
        value = Decimal(weight or "")
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    text = f"{(value * 100).quantize(Decimal('0.1')):f}".removesuffix(".0")
    return text


def _symbol_line(line: SymbolLine) -> str:
    t = _TEXT
    parts = [line.symbol]
    if line.rating is not None:
        parts[0] += f" {rating_word(line.rating)}"
    extra: list[str] = []
    if line.order_status is not None:
        extra.append(_ORDERS.get(line.order_status, line.order_status))
    pct = _pct(line.target_weight)
    if pct is not None and line.rating not in _HOLDISH and line.rating is not None:
        extra.append(t["target"].format(pct=pct))
    return " · ".join([parts[0], *extra])


GROUP_HOLDS_ABOVE = 4
"""With more symbols than this, the ones held without a problem share a line."""


def _symbol_lines(symbols: Sequence[SymbolLine]) -> list[str]:
    """One line per symbol; a long meeting folds its plain holds into one line
    behind a count, so the push stays short when many symbols were analysed."""
    if len(symbols) <= GROUP_HOLDS_ABOVE:
        return [_symbol_line(s) for s in symbols]
    t = _TEXT
    plain = [
        s
        for s in symbols
        if s.rating == "hold" and s.order_status not in _ORDER_PROBLEMS
    ]
    lines = [t["analysed"].format(n=len(symbols))]
    lines += [_symbol_line(s) for s in symbols if s not in plain]
    if plain:
        lines.append(
            t["holds_group"].format(
                n=len(plain), symbols=t["sep"].join(s.symbol for s in plain)
            )
        )
    return lines


def _conclusion_headline(symbols: Sequence[SymbolLine]) -> str:
    t = _TEXT
    rated = [s for s in symbols if s.rating is not None]
    if not rated:
        return t["conclusion"].format(text=t["meeting_over"])
    moving = [s for s in rated if s.rating not in _HOLDISH]
    if moving:
        shown = [f"{s.symbol} {rating_word(s.rating or '')}" for s in moving]
        text = t["sep"].join(shown[:3])
        if len(shown) > 3:
            text += "…"
        return t["conclusion"].format(text=text)
    reviewing = [s.symbol for s in rated if s.rating == "review"]
    if reviewing:
        return t["conclusion"].format(
            text=t["to_review"].format(symbols=t["sep"].join(reviewing))
        )
    return t["conclusion"].format(text=t["no_change"])


_ORDER_PROBLEMS = frozenset({"rejected", "error", "uncertain"})


def _conclusion_status(symbols: Sequence[SymbolLine]) -> str:
    """One coloured line: a problem with an order, an adjustment, a review, or
    no change."""
    t = _TEXT
    rated = [s for s in symbols if s.rating is not None]
    if any(s.order_status in _ORDER_PROBLEMS for s in symbols):
        return t["st_order_problem"]
    if any(s.rating not in _HOLDISH for s in rated):
        return t["st_moved"]
    if any(s.rating == "review" for s in rated):
        return t["st_review"]
    return t["st_hold"]


def _next_lines(
    *,
    model_steps: Sequence[str],
    next_meeting: datetime | None,
    next_release: tuple[str, datetime] | None,
    queued_symbols: Sequence[str],
) -> list[str]:
    """Model-written follow-ups first, then the lines code computed. The two
    lists stay apart until here."""
    t = _TEXT
    lines = [f"· {clip(step, STEP_LIMIT)}" for step in model_steps]
    computed: list[str] = []
    if queued_symbols:
        computed.append(
            t["queued_orders"].format(symbols=t["sep"].join(queued_symbols))
        )
    if next_meeting is not None:
        computed.append(t["next_meeting"].format(when=when_text(next_meeting)))
    if next_release is not None:
        title, starts_at = next_release
        computed.append(
            t["next_release"].format(when=when_text(starts_at), title=clip(title, 80))
        )
    return lines + [f"· {line}" for line in computed]


def render_conclusion(
    *,
    kind: str,
    duration_min: int | None,
    summary: str,
    symbols: Sequence[SymbolLine],
    model_steps: Sequence[str],
    next_meeting: datetime | None,
    next_release: tuple[str, datetime] | None,
    queued_symbols: Sequence[str],
    absent_lines: Sequence[str] = (),
    data_lines: Sequence[str] = (),
    switch_lines: Sequence[str] = (),
    role_lines: Sequence[str] = (),
    reply_hint: bool = False,
) -> RichMessage:
    """The message for a meeting that reached a conclusion."""
    t = _TEXT
    sub = kind_name(kind)
    if duration_min is not None:
        took = (
            t["took"].format(n=duration_min) if duration_min >= 1 else t["took_short"]
        )
        sub = f"{sub} · {took}"
    sections: list[Section] = []
    one_line = clip_sentences(summary, SUMMARY_LIMIT)
    if one_line:
        sections.append(Section(heading=t["one_line"], lines=(one_line,)))
    if symbols:
        sections.append(
            Section(
                heading=t["symbols"],
                lines=tuple(_symbol_lines(symbols)),
            )
        )
    steps = _next_lines(
        model_steps=model_steps,
        next_meeting=next_meeting,
        next_release=next_release,
        queued_symbols=queued_symbols,
    )
    if steps:
        sections.append(Section(heading=t["next"], lines=tuple(steps)))
    if absent_lines:
        sections.append(Section(heading=t["absent"], lines=tuple(absent_lines)))
    if data_lines:
        sections.append(Section(heading=t["data_problems"], lines=tuple(data_lines)))
    if switch_lines:
        sections.append(Section(heading=t["switched"], lines=tuple(switch_lines)))
    # Last, so a long message loses a healthy role's line before the diagnosis.
    if role_lines:
        lines = (*role_lines, t["role_hint"]) if reply_hint else tuple(role_lines)
        sections.append(Section(heading=t["roles"], lines=lines))
    return RichMessage(
        kind=NoticeKind.MEETING,
        emoji="✅",
        headline=_conclusion_headline(symbols),
        subline=sub,
        status=_conclusion_status(symbols),
        sections=tuple(sections),
    )


def render_provider_alert(*, provider: str, reason: str) -> RichMessage:
    """A key or balance problem ("auth" or "quota") that needs a person; names
    the provider only."""
    t = _TEXT
    kind = "quota" if reason == "quota" else "auth"
    return RichMessage(
        kind=NoticeKind.PROVIDER_PAUSED,
        emoji="🔑" if kind == "auth" else "💳",
        headline=t[f"alert_{kind}"].format(provider=provider),
        subline="",
        sections=(
            Section(heading=t["alert_problem"], lines=(t["alert_effect"],)),
            Section(heading=t["alert_todo"], lines=(t[f"alert_{kind}_do"],)),
        ),
    )


@dataclass(frozen=True)
class AbsenceLine:
    """One recorded absence: role id, failure code, tries made."""

    role: str
    code: str
    attempts: int = 1


@dataclass(frozen=True)
class DataProblemLine:
    """One stale or missing data source: the symbol (None for the whole
    meeting), the source id, ``stale`` or ``missing``, and the probe's detail."""

    symbol: str | None
    source: str
    state: str
    detail: str


_DATA_SOURCE_KEYS = {
    "data servers": "data_src_servers",
    "account": "data_src_account",
    "breadth": "data_src_breadth",
    "bars": "data_src_bars",
    "quote": "data_src_quote",
    "news": "data_src_news",
    "earnings": "data_src_earnings",
}
_DATA_DETAIL_CHARS = 80


def render_data_lines(problems: Sequence[DataProblemLine]) -> list[str]:
    """One line per distinct problem, like ``NVDA bars stale (last daily bar
    ...)``. Symbol, source and state are fixed words. Only a stale item shows
    its detail (built by our code from dates, clipped); a missing item never
    does, because its detail can carry raw error text. Empty when none."""
    t = _TEXT
    lines: list[str] = []
    for item in dict.fromkeys(problems):
        key = _DATA_SOURCE_KEYS.get(item.source)
        line = t["data_line"].format(
            who="" if item.symbol is None else f"{item.symbol} ",
            source=t[key] if key is not None else item.source,
            state=t.get(f"data_{item.state}", item.state),
        )
        if item.detail and (item.state == "stale" or item.source == "data servers"):
            detail = item.detail[:_DATA_DETAIL_CHARS]
            line += t["data_detail"].format(detail=detail)
        lines.append(line)
    return lines


def render_absence_lines(absences: Sequence[AbsenceLine]) -> list[str]:
    """One line per failure kind (who, why, tries), then one line of advice per
    kind; empty when nobody was absent. Only fixed words and role ids appear,
    never error text. An unknown code reads as ``unknown``."""
    if not absences:
        return []
    t = _TEXT
    known = {k[4:] for k in t if k.startswith("why_")}
    by_code: dict[str, list[AbsenceLine]] = {}
    for item in absences:
        code = item.code if item.code in known else "unknown"
        by_code.setdefault(code, []).append(item)
    lines: list[str] = []
    for code, items in by_code.items():
        who = t["sep"].join(dict.fromkeys(i.role for i in items))
        most = max(i.attempts for i in items)
        note = t["absent_tried"].format(n=most) if most > 1 else ""
        lines.append(t["absent_line"].format(who=who, why=t[f"why_{code}"]) + note)
    lines.extend(t[f"fix_{code}"] for code in by_code)
    return lines


def tg_text(key: str, **values: object) -> str:
    """One fixed Telegram reply, from the same table as every push."""
    return _TEXT[f"tg_{key}"].format(**values)


def render_reflection_done(
    *,
    headline: str,
    summary: str,
    lesson_changes: int,
    pending: int,
    buttons: bool,
) -> RichMessage:
    """The result of a reflection the user asked for with ``@coach``."""
    t = _TEXT
    sections: list[Section] = []
    one_line = clip_sentences(summary, SUMMARY_LIMIT)
    if one_line:
        sections.append(Section(heading=t["coach_summary"], lines=(one_line,)))
    if lesson_changes:
        sections.append(
            Section(
                heading=t["coach_lessons"],
                lines=(t["coach_lessons_line"].format(n=lesson_changes),),
            )
        )
    line = (
        (t["coach_pending_line"] if buttons else t["coach_pending_web"]).format(
            n=pending
        )
        if pending
        else t["coach_nothing"]
    )
    sections.append(Section(heading=t["coach_pending"], lines=(line,)))
    return RichMessage(
        kind=NoticeKind.MEETING,
        emoji="🎓",
        headline=t["coach_done"].format(headline=clip(headline, 120)),
        subline=t["coach_sub"],
        sections=tuple(sections),
    )


def render_reflection_failed() -> RichMessage:
    """A reflection the user asked for that did not finish; no error text."""
    t = _TEXT
    return RichMessage(
        kind=NoticeKind.MEETING,
        emoji="🎓",
        headline=t["coach_failed"],
        subline=t["coach_sub"],
    )


def render_proposal(kind: str, **values: str) -> str:
    """One coach proposal as plain text, for the message with the buttons."""
    return _TEXT[f"prop_{kind}"].format(**values)


@dataclass(frozen=True)
class RoleLine:
    """One role's part of a finished meeting, for the push."""

    role: str
    name: str
    """Display name; empty when the role has none."""
    state: str
    """"ok", "absent" or "backup"."""
    text: str = ""
    """The role's last words; model-written, so it only ever enters through here."""
    code: str = ""
    """Failure code when absent."""
    symbol: str = ""
    """The symbol the last words are about; empty when they were not about one."""
    missing: tuple[str, ...] = ()
    """Symbols this role was absent on although it spoke on others."""


_DOTS = {"ok": "🟢", "absent": "⚪", "backup": "🔄"}


def render_role_lines(roles: Sequence[RoleLine], *, chars: int) -> list[str]:
    """One line per role: a state dot, the role to @, and what it said (cut to
    ``chars``). An absent role says why in fixed words. Problem roles come
    first so a long message loses a healthy role before a missing one."""
    t = _TEXT
    known = {k[4:] for k in t if k.startswith("why_")}
    ranked = sorted(roles, key=lambda r: r.state == "ok")
    lines: list[str] = []
    for item in ranked:
        if item.state == "absent":
            code = item.code if item.code in known else "unknown"
            text = t["role_absent"].format(why=t[f"why_{code}"])
        else:
            text = clip_sentences(item.text, chars, stretch=1.5) or t["role_private"]
            if item.symbol:
                text = f"[{item.symbol}] {text}"
            if item.state == "backup":
                text += t["role_backup"]
            if item.missing:
                text += t["role_missing"].format(symbols=t["sep"].join(item.missing))
        name = f"({item.name})" if item.name else ""
        lines.append(
            t["role_line"].format(
                dot="🟡" if item.missing else _DOTS.get(item.state, "🟢"),
                role=item.role,
                name=name,
                text=text,
            )
        )
    return lines


def render_switch_lines(switches: Sequence[tuple[str, str]]) -> list[str]:
    """One line per backup model with the roles it answered for."""
    t = _TEXT
    by_model: dict[str, list[str]] = {}
    for role, model in switches:
        by_model.setdefault(model, []).append(role)
    return [
        t["switched_line"].format(who=t["sep"].join(dict.fromkeys(roles)), model=model)
        for model, roles in by_model.items()
    ]


def render_incomplete(*, kind: str, reason: str) -> RichMessage:
    """A short honest line for a meeting that ended without a conclusion;
    ``reason`` is "timeout", "failed" or "interrupted"."""
    t = _TEXT
    return RichMessage(
        kind=NoticeKind.MEETING,
        emoji="⚠️",
        headline=t["incomplete"],
        subline=kind_name(kind),
        status=t["st_incomplete"],
        sections=(Section(heading=t["doing"], lines=(t[reason], t["check_record"])),),
    )


def safe_message[T: RichMessage](
    build: Callable[[], T], fallback: Callable[[], Notice | RichMessage]
) -> Notice | RichMessage:
    """``build()``, or ``fallback()`` if building raised: a formatting bug must
    never cost a push."""
    try:
        return build()
    except Exception:
        logger.exception("push formatting failed; sending the plain fallback")
        return fallback()
