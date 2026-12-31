from datetime import date
from decimal import Decimal

from core.settings import RiskSettings
from mcp_servers.broker.state import (
    RiskState,
    apply_cash_flow,
    apply_equity,
    apply_seen_cash_flow,
    clear_drawdown_halt,
    initial_state,
    is_flow_seen,
    rebase_equity,
    record_opening_order,
)

DAY = date(2026, 11, 18)
NEXT_DAY = date(2026, 11, 19)


def _state(**overrides: object) -> RiskState:
    values: dict[str, object] = {
        "trading_date": DAY,
        "day_baseline_equity_usd": Decimal("10000"),
        "peak_equity_usd": Decimal("10000"),
        "last_equity_usd": Decimal("10000"),
        "opening_orders_today": 0,
        "is_daily_loss_halted": False,
        "is_drawdown_halted": False,
    }
    values.update(overrides)
    return RiskState(**values)  # type: ignore[arg-type]


def test_initial_state_uses_equity_as_baseline_and_peak() -> None:
    assert initial_state(DAY, Decimal("10000")) == _state()


def test_new_ny_date_resets_baseline_and_opening_count(risk: RiskSettings) -> None:
    state = _state(
        opening_orders_today=3,
        day_baseline_equity_usd=Decimal("9000"),
        last_equity_usd=Decimal("9600"),
    )
    updated = apply_equity(state, NEXT_DAY, Decimal("9500"), risk)
    assert updated.trading_date == NEXT_DAY
    assert updated.opening_orders_today == 0
    # Final review I5: the new day starts from the last equity seen, not from
    # whatever equity the first call of the day happens to observe.
    assert updated.day_baseline_equity_usd == Decimal("9600")


def test_overnight_gap_down_trips_daily_loss_halt(risk: RiskSettings) -> None:
    updated = apply_equity(_state(), NEXT_DAY, Decimal("9700"), risk)
    assert updated.is_daily_loss_halted


def test_apply_equity_records_last_equity(risk: RiskSettings) -> None:
    updated = apply_equity(_state(), DAY, Decimal("10123"), risk)
    assert updated.last_equity_usd == Decimal("10123")


def test_cash_flow_shifts_last_equity(risk: RiskSettings) -> None:
    after_deposit = apply_cash_flow(_state(), Decimal("1000"))
    assert after_deposit.last_equity_usd == Decimal("11000")
    next_day = apply_equity(after_deposit, NEXT_DAY, Decimal("11000"), risk)
    assert not next_day.is_daily_loss_halted


def test_same_date_keeps_opening_count(risk: RiskSettings) -> None:
    state = _state(opening_orders_today=3)
    assert apply_equity(state, DAY, Decimal("10000"), risk).opening_orders_today == 3


def test_peak_tracks_new_high(risk: RiskSettings) -> None:
    updated = apply_equity(_state(), DAY, Decimal("10500"), risk)
    assert updated.peak_equity_usd == Decimal("10500")


def test_daily_loss_halt_triggers_at_exactly_two_percent(risk: RiskSettings) -> None:
    assert apply_equity(_state(), DAY, Decimal("9800"), risk).is_daily_loss_halted


def test_daily_loss_halt_not_triggered_just_above_limit(risk: RiskSettings) -> None:
    updated = apply_equity(_state(), DAY, Decimal("9800.01"), risk)
    assert not updated.is_daily_loss_halted


def test_daily_loss_halt_stays_for_the_day_after_recovery(
    risk: RiskSettings,
) -> None:
    halted = apply_equity(_state(), DAY, Decimal("9700"), risk)
    assert apply_equity(halted, DAY, Decimal("10000"), risk).is_daily_loss_halted


def test_daily_loss_halt_clears_next_day(risk: RiskSettings) -> None:
    halted = apply_equity(_state(), DAY, Decimal("9700"), risk)
    assert not apply_equity(
        halted, NEXT_DAY, Decimal("9700"), risk
    ).is_daily_loss_halted


def test_drawdown_halt_triggers_at_exactly_ten_percent_from_peak(
    risk: RiskSettings,
) -> None:
    state = _state(peak_equity_usd=Decimal("12000"))
    assert apply_equity(state, DAY, Decimal("10800"), risk).is_drawdown_halted


def test_drawdown_halt_not_triggered_just_above_limit(risk: RiskSettings) -> None:
    state = _state(peak_equity_usd=Decimal("12000"))
    assert not apply_equity(state, DAY, Decimal("10800.01"), risk).is_drawdown_halted


def test_drawdown_halt_persists_across_days(risk: RiskSettings) -> None:
    halted = _state(is_drawdown_halted=True)
    assert apply_equity(halted, NEXT_DAY, Decimal("11000"), risk).is_drawdown_halted


def test_deposit_does_not_count_as_profit(risk: RiskSettings) -> None:
    after_deposit = apply_cash_flow(_state(), Decimal("1000"))
    assert after_deposit.day_baseline_equity_usd == Decimal("11000")
    assert after_deposit.peak_equity_usd == Decimal("11000")
    updated = apply_equity(after_deposit, DAY, Decimal("11000"), risk)
    assert not updated.is_daily_loss_halted
    assert not updated.is_drawdown_halted


def test_withdrawal_does_not_count_as_loss(risk: RiskSettings) -> None:
    after_withdrawal = apply_cash_flow(_state(), Decimal("-3000"))
    updated = apply_equity(after_withdrawal, DAY, Decimal("7000"), risk)
    assert not updated.is_daily_loss_halted
    assert not updated.is_drawdown_halted


def test_record_opening_order_increments_count() -> None:
    assert record_opening_order(_state()).opening_orders_today == 1


def test_clear_drawdown_halt_resets_peak_to_current_equity(
    risk: RiskSettings,
) -> None:
    halted = _state(peak_equity_usd=Decimal("12000"), is_drawdown_halted=True)
    cleared = clear_drawdown_halt(halted, Decimal("10000"))
    assert not cleared.is_drawdown_halted
    assert cleared.peak_equity_usd == Decimal("10000")
    assert not apply_equity(cleared, DAY, Decimal("10000"), risk).is_drawdown_halted


def test_empty_account_does_not_latch_drawdown_halt(risk: RiskSettings) -> None:
    empty = initial_state(DAY, Decimal("0"))
    updated = apply_equity(empty, DAY, Decimal("0"), risk)
    assert not updated.is_drawdown_halted
    assert not updated.is_daily_loss_halted


def test_a_flow_is_seen_when_the_last_equity_already_holds_it() -> None:
    assert is_flow_seen(Decimal("11010"), Decimal("11000"), Decimal("1000"))
    assert not is_flow_seen(Decimal("10010"), Decimal("11000"), Decimal("1000"))
    assert is_flow_seen(Decimal("7020"), Decimal("7000"), Decimal("-3000"))


def test_seen_deposit_shifts_baseline_and_an_older_peak(risk: RiskSettings) -> None:
    # The peak 10500 came before the deposit; the last observation (10300)
    # already counted a 500 deposit as gain, on top of 9800 before it.
    state = _state(peak_equity_usd=Decimal("10500"), last_equity_usd=Decimal("10300"))
    after = apply_seen_cash_flow(state, Decimal("500"))
    assert after.day_baseline_equity_usd == Decimal("10500")
    assert after.peak_equity_usd == Decimal("11000")
    assert after.last_equity_usd == Decimal("10300")
    updated = apply_equity(after, DAY, Decimal("10300"), risk)
    assert not updated.is_drawdown_halted
    assert not updated.is_daily_loss_halted


def test_seen_deposit_keeps_a_peak_set_after_it(risk: RiskSettings) -> None:
    state = _state(peak_equity_usd=Decimal("11000"), last_equity_usd=Decimal("11000"))
    after = apply_seen_cash_flow(state, Decimal("1000"))
    assert after.peak_equity_usd == Decimal("11000")
    assert not apply_equity(after, DAY, Decimal("11000"), risk).is_drawdown_halted


def test_rebase_restarts_baseline_and_peak_but_keeps_halts() -> None:
    state = _state(opening_orders_today=2, is_drawdown_halted=True)
    after = rebase_equity(state, Decimal("500"))
    assert after.day_baseline_equity_usd == Decimal("500")
    assert after.peak_equity_usd == Decimal("500")
    assert after.last_equity_usd == Decimal("500")
    assert after.opening_orders_today == 2
    assert after.is_drawdown_halted
