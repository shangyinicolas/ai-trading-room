"""Turn meeting speeches and decisions into the calls a role made."""

import logging
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from core.calendar import TradingCalendar
from core.clock import NEW_YORK, require_aware
from trackrecord.models import Call, CallKind, SourceRow

logger = logging.getLogger(__name__)

_OPEN = time(9, 30)
_SEARCH_DAYS = 10
_QUANTUM = Decimal("0.0001")
_VIEW_SIGNAL = {
    "bullish": Decimal(1),
    "neutral": Decimal(0),
    "bearish": Decimal(-1),
}
_RATING_SIGNAL = {
    "buy": Decimal(1),
    "overweight": Decimal("0.5"),
    "hold": Decimal(0),
    "review": Decimal(0),
    "underweight": Decimal("-0.5"),
    "sell": Decimal(-1),
}
_FINAL_ROLE = "portfolio_manager"


def entry_day(made_at: datetime, calendar: TradingCalendar) -> date:
    """First session whose open a call made at ``made_at`` can still be filled at."""
    local = require_aware(made_at).astimezone(NEW_YORK)
    if calendar.is_trading_day(local.date()) and local.time() < _OPEN:
        return local.date()
    for offset in range(1, _SEARCH_DAYS + 1):
        day = local.date() + timedelta(days=offset)
        if calendar.is_trading_day(day):
            return day
    raise ValueError(f"no trading day within {_SEARCH_DAYS} days of {local.date()}")


def analyst_signal(content: dict[str, Any]) -> tuple[Decimal, dict[str, Any]] | None:
    view = content.get("view")
    if view not in _VIEW_SIGNAL:
        return None
    raw_claims = content.get("claims")
    claims = [c for c in raw_claims or [] if isinstance(c, dict)]
    stance_known = any("stance" in claim for claim in claims)
    bullish = sum(1 for claim in claims if claim.get("stance") == "bullish")
    bearish = sum(1 for claim in claims if claim.get("stance") == "bearish")
    signal = _VIEW_SIGNAL[view]
    if stance_known:
        tilt = Decimal(bullish - bearish) / Decimal(len(claims))
        signal = (signal + tilt) / 2
    detail = {
        "view": view,
        "bullish": bullish,
        "bearish": bearish,
        "claims": len(claims),
        "stance_known": stance_known,
    }
    return signal.quantize(_QUANTUM), detail


def rating_signal(rating: str) -> Decimal | None:
    return _RATING_SIGNAL.get(rating)


def build_calls(
    speeches: Sequence[SourceRow],
    decisions: Sequence[SourceRow],
    calendar: TradingCalendar,
) -> list[Call]:
    calls: list[Call] = []
    for row in speeches:
        try:
            call = _analyst_call(row, calendar)
        except (ValueError, KeyError, TypeError, ArithmeticError) as error:
            logger.warning(
                "skipped speech call %s/%s/%s: %s",
                row.meeting_id,
                row.role_id,
                row.symbol,
                error,
            )
            continue
        calls.append(call)
    for row in decisions:
        for key, role_id, kind in (
            ("trader", "trader", CallKind.TRADER),
            ("final", _FINAL_ROLE, CallKind.FINAL),
        ):
            if key not in row.content:
                continue
            try:
                calls.append(_decision_call(row, key, role_id, kind, calendar))
            except (ValueError, KeyError, TypeError, ArithmeticError) as error:
                logger.warning(
                    "skipped %s call %s/%s: %s", key, row.meeting_id, row.symbol, error
                )
    return calls


def _call_id(meeting_id: str, role_id: str, symbol: str) -> str:
    return f"{meeting_id}:{role_id}:{symbol}"


def _analyst_call(row: SourceRow, calendar: TradingCalendar) -> Call:
    result = analyst_signal(row.content)
    if result is None:
        raise ValueError(f"unknown view {row.content.get('view')!r}")
    signal, detail = result
    return Call(
        call_id=_call_id(row.meeting_id, row.role_id, row.symbol),
        meeting_id=row.meeting_id,
        role_id=row.role_id,
        symbol=row.symbol,
        kind=CallKind.ANALYST,
        made_at=row.at,
        entry_day=entry_day(row.at, calendar),
        label=detail["view"],
        signal=signal,
        detail=detail,
    )


def _decision_call(
    row: SourceRow,
    key: str,
    role_id: str,
    kind: CallKind,
    calendar: TradingCalendar,
) -> Call:
    part = row.content[key]
    rating = part["rating"]
    signal = rating_signal(rating)
    if signal is None:
        raise ValueError(f"unknown rating {rating!r}")
    return Call(
        call_id=_call_id(row.meeting_id, role_id, row.symbol),
        meeting_id=row.meeting_id,
        role_id=role_id,
        symbol=row.symbol,
        kind=kind,
        made_at=row.at,
        entry_day=entry_day(row.at, calendar),
        label=rating,
        signal=signal,
        detail={"rating": rating, "target_weight_pct": part.get("target_weight_pct")},
    )
