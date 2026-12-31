"""The current time and market session, given to every role on every request.

Models do not know today's date; without it they can treat old news as new.
"""

from datetime import time

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, UTC, Clock

_PRE_MARKET = time(4, 0)
_OPEN = time(9, 30)
_CLOSE = time(16, 0)
_AFTER_HOURS_END = time(20, 0)


def session(clock: Clock, calendar: TradingCalendar) -> str:
    """Regular-hours view; early closes and the overnight session are not modelled."""
    now = clock.now().astimezone(NEW_YORK)
    if not calendar.is_trading_day(now.date()):
        return "market closed"
    clock_time = now.time()
    if _OPEN <= clock_time < _CLOSE:
        return "regular session"
    if _PRE_MARKET <= clock_time < _OPEN:
        return "pre-market"
    if _CLOSE <= clock_time < _AFTER_HOURS_END:
        return "after-hours"
    return "market closed"


def time_context(clock: Clock, calendar: TradingCalendar) -> str:
    now = clock.now()
    new_york = now.astimezone(NEW_YORK)
    return (
        f"Current time: {new_york:%Y-%m-%d %H:%M} New York "
        f"({now.astimezone(UTC):%H:%M} UTC). "
        f"US trading date {calendar.ny_date(now)}, {session(clock, calendar)}. "
        "Anything older than this is not news."
    )
