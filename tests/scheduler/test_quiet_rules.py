"""Which mornings count as quiet."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

from meeting.store import QuietBaseline
from scheduler.quiet import Morning, changes, summary
from scheduler.settings import QuietCheckSettings

DAY = date(2026, 12, 1)
SETTINGS = QuietCheckSettings()
BASELINE = QuietBaseline(
    day=date(2026, 11, 30),
    meeting_id="m-1",
    recorded_at=datetime(2026, 11, 30, 14, 31, tzinfo=UTC),
    holdings={"NVDA": Decimal(10)},
    list_symbols=("AAPL", "NVDA"),
    prices={"NVDA": Decimal(100), "AAPL": Decimal(200)},
)
QUIET = Morning(
    day=DAY,
    holdings={"NVDA": Decimal(10)},
    list_symbols=("AAPL", "NVDA"),
    prices={"NVDA": Decimal("101"), "AAPL": Decimal("199")},
    earnings={"NVDA": None, "AAPL": date(2027, 1, 28)},
    queued_orders=0,
    meetings_since=0,
    trading_days_since=1,
)


def test_a_quiet_morning_has_no_changes() -> None:
    assert changes(QUIET, BASELINE, SETTINGS) == []


def test_no_baseline_is_a_change() -> None:
    assert changes(QUIET, None, SETTINGS) == ["no baseline"]


def test_disabled_check_is_a_change() -> None:
    disabled = QuietCheckSettings(enabled=False)
    assert changes(QUIET, BASELINE, disabled) == ["quiet check disabled"]


def test_full_meeting_due_on_the_third_trading_day() -> None:
    assert changes(replace(QUIET, trading_days_since=2), BASELINE, SETTINGS) == []
    assert changes(replace(QUIET, trading_days_since=3), BASELINE, SETTINGS) == [
        "full meeting due (3 trading days)"
    ]


def test_holdings_change() -> None:
    morning = replace(QUIET, holdings={"NVDA": Decimal(12)})
    assert changes(morning, BASELINE, SETTINGS) == ["holdings changed"]


def test_list_change() -> None:
    morning = replace(
        QUIET,
        list_symbols=("NVDA", "TSLA"),
        prices={"NVDA": Decimal(100), "TSLA": Decimal(300)},
        earnings={},
    )
    assert "list changed" in changes(morning, BASELINE, SETTINGS)


def test_a_move_of_three_percent_is_a_change() -> None:
    morning = replace(QUIET, prices={"NVDA": Decimal("103"), "AAPL": Decimal(200)})
    assert changes(morning, BASELINE, SETTINGS) == ["NVDA moved 3.0%"]
    below = replace(QUIET, prices={"NVDA": Decimal("102.9"), "AAPL": Decimal(200)})
    assert changes(below, BASELINE, SETTINGS) == []
    down = replace(QUIET, prices={"NVDA": Decimal("96"), "AAPL": Decimal(200)})
    assert changes(down, BASELINE, SETTINGS) == ["NVDA moved -4.0%"]


def test_unavailable_prices_are_changes() -> None:
    now_missing = replace(QUIET, prices={"NVDA": None, "AAPL": Decimal(200)})
    assert changes(now_missing, BASELINE, SETTINGS) == ["NVDA price unavailable"]
    base_missing = replace(BASELINE, prices={"NVDA": None, "AAPL": Decimal(200)})
    assert changes(QUIET, base_missing, SETTINGS) == ["NVDA price unavailable"]


def test_near_earnings_is_a_change() -> None:
    morning = replace(QUIET, earnings={"NVDA": date(2026, 12, 3), "AAPL": None})
    assert changes(morning, BASELINE, SETTINGS) == ["NVDA earnings on 2026-12-03"]
    later = replace(QUIET, earnings={"NVDA": date(2026, 12, 4), "AAPL": None})
    assert changes(later, BASELINE, SETTINGS) == []


def test_queued_orders_and_other_meetings_are_changes() -> None:
    morning = replace(QUIET, queued_orders=2, meetings_since=1)
    assert changes(morning, BASELINE, SETTINGS) == [
        "2 queued orders",
        "1 meeting since the last full one",
    ]


def test_summary_lists_moves_holdings_and_days() -> None:
    lines = summary(QUIET, BASELINE)
    text = "\n".join(lines)
    assert "NVDA +1.0%" in text
    assert "AAPL -0.5%" in text
    assert "NVDA 10" in text
    assert "1 trading day" in text


# --- unknown earnings and trading days ----------------------------------


def test_unknown_earnings_is_a_change() -> None:
    morning = replace(QUIET, earnings_unknown=("NVDA",))
    assert changes(morning, BASELINE, SETTINGS) == ["NVDA earnings date unknown"]


def test_earnings_window_counts_trading_days() -> None:
    # Wednesday before Thanksgiving: Thursday is closed, so Monday the 30th is
    # two trading days away although five calendar days.
    wednesday = replace(
        QUIET,
        day=date(2026, 11, 25),
        earnings={"NVDA": date(2026, 11, 30), "AAPL": None},
    )
    assert changes(wednesday, BASELINE, SETTINGS) == ["NVDA earnings on 2026-11-30"]
    later = replace(wednesday, earnings={"NVDA": date(2026, 12, 1), "AAPL": None})
    assert changes(later, BASELINE, SETTINGS) == []


def test_important_waiting_news_is_a_change() -> None:
    morning = replace(QUIET, briefing_important=2)
    assert changes(morning, BASELINE, SETTINGS) == ["2 important news items waiting"]


def test_no_important_news_leaves_the_morning_quiet() -> None:
    assert changes(replace(QUIET, briefing_important=0), BASELINE, SETTINGS) == []
