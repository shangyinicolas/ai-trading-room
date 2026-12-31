"""US equity trading calendar; the only source of "today" and "trading day"."""

from datetime import date, datetime, time

import pandas_market_calendars as mcal

from core.clock import NEW_YORK, require_aware

_OPEN = time(9, 30)


class TradingCalendar:
    def __init__(self, exchange: str = "XNYS") -> None:
        self._calendar = mcal.get_calendar(exchange)
        self._sessions_by_year: dict[int, frozenset[date]] = {}
        self._closes_by_year: dict[int, dict[date, time]] = {}

    def ny_date(self, moment: datetime) -> date:
        """Calendar date in New York for an aware ``moment``."""
        return require_aware(moment).astimezone(NEW_YORK).date()

    def is_trading_day(self, day: date) -> bool:
        return day in self._sessions(day.year)

    def trading_days_after(self, start: date, end: date) -> int:
        """Number of trading sessions in ``(start, end]``; 0 if end <= start."""
        if end <= start:
            return 0
        return sum(
            1
            for year in range(start.year, end.year + 1)
            for session in self._sessions(year)
            if start < session <= end
        )

    def is_regular_session(self, moment: datetime) -> bool:
        """True from 9:30 New York time until the session's close."""
        local = require_aware(moment).astimezone(NEW_YORK)
        close = self.close_time(local.date())
        return close is not None and _OPEN <= local.time() < close

    def close_time(self, day: date) -> time | None:
        """New York closing time of the session on ``day`` (13:00 on early
        closes), or None when the market is shut."""
        closes = self._closes_by_year.get(day.year)
        if closes is None:
            schedule = self._calendar.schedule(
                start_date=f"{day.year}-01-01", end_date=f"{day.year}-12-31"
            )
            closes = {
                session.date(): close.tz_convert(NEW_YORK).time()
                for session, close in zip(
                    schedule.index, schedule["market_close"], strict=True
                )
            }
            self._closes_by_year[day.year] = closes
        return closes.get(day)

    def _sessions(self, year: int) -> frozenset[date]:
        sessions = self._sessions_by_year.get(year)
        if sessions is None:
            schedule = self._calendar.schedule(
                start_date=f"{year}-01-01", end_date=f"{year}-12-31"
            )
            sessions = frozenset(ts.date() for ts in schedule.index)
            self._sessions_by_year[year] = sessions
        return sessions
