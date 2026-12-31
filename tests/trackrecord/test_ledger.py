from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from core.calendar import TradingCalendar
from core.clock import UTC
from trackrecord.ledger import analyst_signal, build_calls, entry_day, rating_signal
from trackrecord.models import CallKind, SourceRow

NY = ZoneInfo("America/New_York")


def at(y: int, m: int, d: int, hh: int, mm: int) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=NY).astimezone(UTC)


def test_entry_day_premarket_is_same_day() -> None:
    assert entry_day(at(2026, 12, 15, 8, 30), TradingCalendar()) == date(2026, 12, 15)


def test_entry_day_after_open_is_next_trading_day() -> None:
    assert entry_day(at(2026, 12, 11, 10, 0), TradingCalendar()) == date(2026, 12, 14)


def test_entry_day_holiday_skips_to_next_session() -> None:
    assert entry_day(at(2026, 12, 25, 8, 0), TradingCalendar()) == date(2026, 12, 28)


def test_analyst_signal_mixes_view_and_claims() -> None:
    content = {
        "view": "neutral",
        "claims": [
            {"stance": "bullish"},
            {"stance": "bullish"},
            {"stance": "bearish"},
            {"stance": "neutral"},
        ],
    }
    result = analyst_signal(content)
    assert result is not None
    signal, detail = result
    assert signal == Decimal("0.1250")
    assert detail["stance_known"] is True
    assert detail["bullish"] == 2
    assert detail["bearish"] == 1


def test_analyst_signal_old_speech_uses_view_only() -> None:
    result = analyst_signal(
        {"view": "bearish", "claims": [{"text": "x"}, {"text": "y"}]}
    )
    assert result is not None
    assert result[0] == Decimal("-1.0000")
    assert result[1]["stance_known"] is False


def test_analyst_signal_without_claims() -> None:
    first = analyst_signal({"view": "bullish"})
    second = analyst_signal({"view": "bullish", "claims": []})
    assert first is not None
    assert second is not None
    assert first[0] == Decimal("1.0000")
    assert second[0] == Decimal("1.0000")


def test_analyst_signal_unknown_view_is_none() -> None:
    assert analyst_signal({"view": "sideways"}) is None


def test_rating_signal_map() -> None:
    ratings = ("buy", "overweight", "hold", "review", "underweight", "sell")
    assert [rating_signal(r) for r in ratings] == [
        Decimal(1),
        Decimal("0.5"),
        Decimal(0),
        Decimal(0),
        Decimal("-0.5"),
        Decimal(-1),
    ]
    assert rating_signal("moon") is None


def test_build_calls_from_decision_makes_trader_and_final() -> None:
    row = SourceRow(
        "m1",
        "",
        "XLC",
        at(2026, 12, 15, 8, 40),
        {
            "trader": {"rating": "overweight", "target_weight_pct": "0.05"},
            "final": {"rating": "hold", "target_weight_pct": "0"},
        },
    )
    calls = build_calls([], [row], TradingCalendar())
    assert {(c.role_id, c.kind, c.signal) for c in calls} == {
        ("trader", CallKind.TRADER, Decimal("0.5")),
        ("portfolio_manager", CallKind.FINAL, Decimal(0)),
    }
    assert {c.call_id for c in calls} == {"m1:trader:XLC", "m1:portfolio_manager:XLC"}
    assert all(c.entry_day == date(2026, 12, 15) for c in calls)


def test_build_calls_from_speech() -> None:
    row = SourceRow(
        "m1",
        "technical_analyst",
        "XLC",
        at(2026, 12, 15, 10, 0),
        {"view": "bullish"},
    )
    (call,) = build_calls([row], [], TradingCalendar())
    assert call.call_id == "m1:technical_analyst:XLC"
    assert call.kind is CallKind.ANALYST
    assert call.label == "bullish"
    assert call.entry_day == date(2026, 12, 16)


def test_unknown_rating_is_skipped() -> None:
    content = {"trader": {"rating": "moon"}}
    row = SourceRow("m1", "", "XLC", at(2026, 12, 15, 8, 40), content)
    assert build_calls([], [row], TradingCalendar()) == []


def test_missing_key_is_skipped() -> None:
    content: dict[str, Any] = {"final": {}}
    row = SourceRow("m1", "", "XLC", at(2026, 12, 15, 8, 40), content)
    assert build_calls([], [row], TradingCalendar()) == []
