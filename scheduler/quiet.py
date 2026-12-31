"""Whether a pre-market morning is quiet enough to skip the full meeting.
Pure: the scheduler gathers the facts, these rules judge them.
Every doubt counts as a change, so the full meeting runs."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cache

from core.calendar import TradingCalendar
from meeting.store import QuietBaseline
from scheduler.settings import QuietCheckSettings


@dataclass(frozen=True)
class Morning:
    day: date
    holdings: dict[str, Decimal]
    list_symbols: tuple[str, ...]
    prices: dict[str, Decimal | None]
    """Latest price of every symbol in holdings and the list; None if unavailable."""
    earnings: dict[str, date | None]
    """Next earnings date per symbol; None when none is known or unavailable."""
    queued_orders: int
    meetings_since: int
    """Meetings started after the baseline's meeting."""
    trading_days_since: int
    """Trading days from the baseline's day to today (1 = the next trading day)."""
    earnings_unknown: tuple[str, ...] = ()
    """Symbols whose earnings lookup failed; a doubt, so a change."""
    briefing_important: int = 0
    """Queued news items that are a change on their own."""


@cache
def _calendar() -> TradingCalendar:
    return TradingCalendar()


def _symbols(morning: Morning) -> list[str]:
    return sorted(set(morning.holdings) | set(morning.list_symbols))


def _move(now: Decimal, base: Decimal) -> Decimal:
    return now / base - 1


def _pct(value: Decimal, *, sign: bool = False) -> str:
    text = f"{value * 100:+.1f}%" if sign else f"{value * 100:.1f}%"
    return text


def changes(
    morning: Morning, baseline: QuietBaseline | None, settings: QuietCheckSettings
) -> list[str]:
    """Why the full meeting must run; empty means the morning is quiet."""
    if not settings.enabled:
        return ["quiet check disabled"]
    if baseline is None:
        return ["no baseline"]
    found: list[str] = []
    if morning.trading_days_since >= settings.full_meeting_every_days:
        found.append(
            f"full meeting due ({settings.full_meeting_every_days} trading days)"
        )
    if morning.holdings != baseline.holdings:
        found.append("holdings changed")
    if set(morning.list_symbols) != set(baseline.list_symbols):
        found.append("list changed")
    for symbol in _symbols(morning):
        if symbol not in baseline.prices:
            continue  # new to the list or holdings: already a change above
        now, base = morning.prices.get(symbol), baseline.prices[symbol]
        if now is None or base is None or base <= 0:
            found.append(f"{symbol} price unavailable")
            continue
        move = _move(now, base)
        if abs(move) >= settings.move_pct:
            found.append(f"{symbol} moved {_pct(move)}")
    for symbol in _symbols(morning):
        if symbol in morning.earnings_unknown:
            found.append(f"{symbol} earnings date unknown")
            continue
        upcoming = morning.earnings.get(symbol)
        if (
            upcoming is not None
            and upcoming >= morning.day
            and _calendar().trading_days_after(morning.day, upcoming)
            <= settings.earnings_within_days
        ):
            found.append(f"{symbol} earnings on {upcoming.isoformat()}")
    if morning.briefing_important:
        found.append(f"{morning.briefing_important} important news items waiting")
    if morning.queued_orders:
        found.append(f"{morning.queued_orders} queued orders")
    if morning.meetings_since:
        plural = "s" if morning.meetings_since > 1 else ""
        found.append(
            f"{morning.meetings_since} meeting{plural} since the last full one"
        )
    return found


def summary(morning: Morning, baseline: QuietBaseline) -> list[str]:
    """What the manager reads on a quiet morning."""
    days = morning.trading_days_since
    lines = [
        f"Last full pre-market meeting: {baseline.day.isoformat()} "
        f"({days} trading day{'s' if days != 1 else ''} ago)."
    ]
    moves: list[str] = []
    for symbol in _symbols(morning):
        now, base = morning.prices.get(symbol), baseline.prices.get(symbol)
        if now is not None and base is not None and base > 0:
            moves.append(f"{symbol} {_pct(_move(now, base), sign=True)} (now {now})")
    lines.append("Moves since then: " + ("; ".join(moves) or "none") + ".")
    held = ", ".join(f"{s} {q}" for s, q in sorted(morning.holdings.items()))
    lines.append(f"Holdings: {held or 'none'}.")
    lines.append(f"Consideration list: {', '.join(morning.list_symbols) or 'empty'}.")
    return lines
