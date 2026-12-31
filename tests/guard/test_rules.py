from datetime import date
from decimal import Decimal

from core.calendar import TradingCalendar
from core.settings import load_example_settings
from guard.rules import Holding, SellAction, plan_sells, refresh_lots
from guard.settings import GuardSettings
from guard.store import Lot
from tests.meeting.harness import CONFIG_DIR

TODAY = date(2026, 11, 18)
CALENDAR = TradingCalendar()
SETTINGS = load_example_settings(GuardSettings, "guard", CONFIG_DIR)


def _holding(
    symbol: str, qty: str, cost: str, price: str | None, value: str | None = None
) -> Holding:
    price_d = None if price is None else Decimal(price)
    worth = Decimal(value) if value else Decimal(qty) * (price_d or Decimal(cost))
    return Holding(symbol, Decimal(qty), Decimal(cost), price_d, worth)


def _lots(
    holdings: list[Holding], atr: str | None = "5", seen: date = TODAY
) -> dict[str, Lot]:
    atrs = {h.symbol: None if atr is None else Decimal(atr) for h in holdings}
    return refresh_lots(holdings, {}, atrs, {}, seen, SETTINGS)


def _plan(
    holdings: list[Holding], lots: dict[str, Lot], **kw: object
) -> list[SellAction]:
    options: dict[str, object] = {"inverse": (), "drawdown_halted": False}
    options.update(kw)
    return plan_sells(
        holdings,
        lots,
        inverse=options["inverse"],  # type: ignore[arg-type]
        drawdown_halted=options["drawdown_halted"],  # type: ignore[arg-type]
        today=TODAY,
        calendar=CALENDAR,
        settings=SETTINGS,
    )


def test_example_settings() -> None:
    assert SETTINGS.tick_s == 5
    assert SETTINGS.stop_atr == 2
    assert SETTINGS.take_atr == 3
    assert SETTINGS.inverse_max_days == 5


def test_stop_and_take_from_entry_atr() -> None:
    lots = _lots([_holding("NVDA", "2", "100", "100")])
    assert lots["NVDA"].stop_usd == Decimal("90")
    assert lots["NVDA"].take_usd == Decimal("115")
    stop = _plan([_holding("NVDA", "2", "100", "89.9")], lots)
    take = _plan([_holding("NVDA", "2", "100", "115")], lots)
    calm = _plan([_holding("NVDA", "2", "100", "100")], lots)
    assert [(a.reason, a.qty) for a in stop] == [("stop", Decimal("2"))]
    assert [a.reason for a in take] == ["take"]
    assert calm == []


def test_levels_do_not_drift_with_a_new_atr() -> None:
    held = [_holding("NVDA", "2", "100", "100")]
    lots = _lots(held)
    again = refresh_lots(held, lots, {"NVDA": Decimal("20")}, {}, TODAY, SETTINGS)
    assert again["NVDA"].stop_usd == Decimal("90")


def test_missing_atr_is_filled_in_later() -> None:
    held = [_holding("NVDA", "2", "100", "100")]
    lots = _lots(held, atr=None)
    assert lots["NVDA"].stop_usd is None
    later = refresh_lots(held, lots, {"NVDA": Decimal("5")}, {}, TODAY, SETTINGS)
    assert later["NVDA"].stop_usd == Decimal("90")
    assert later["NVDA"].first_seen == TODAY


def test_no_atr_no_stop_but_drawdown_still_sells() -> None:
    held = [_holding("NVDA", "2", "100", "50")]
    lots = _lots(held, atr=None)
    assert _plan(held, lots) == []
    (action,) = _plan(held, lots, drawdown_halted=True)
    assert action.reason == "drawdown"
    assert action.qty == Decimal("2")


def test_drawdown_sells_everything() -> None:
    held = [_holding("NVDA", "2", "100", "100"), _holding("SPY", "1", "500", "500")]
    actions = _plan(held, _lots(held), drawdown_halted=True)
    assert {(a.symbol, a.reason) for a in actions} == {
        ("NVDA", "drawdown"),
        ("SPY", "drawdown"),
    }


def test_inverse_expires_after_five_trading_days() -> None:
    held = [_holding("SPY", "10", "500", "500"), _holding("SH", "5", "40", "40")]
    fresh = _lots(held, seen=date(2026, 11, 12))
    old = _lots(held, seen=date(2026, 11, 11))
    assert _plan(held, fresh, inverse={"SH"}) == []
    (action,) = _plan(held, old, inverse={"SH"})
    assert (action.symbol, action.reason, action.qty) == (
        "SH",
        "inverse-expiry",
        Decimal("5"),
    )


def test_inverse_excess_reduced_to_long_value() -> None:
    held = [_holding("SPY", "1", "100", "100"), _holding("SH", "10", "40", "40")]
    (action,) = _plan(held, _lots(held), inverse={"SH"})
    # 400 of inverse against 100 of longs: sell 300 worth, 7.5 -> 8 shares.
    assert (action.symbol, action.reason, action.qty) == (
        "SH",
        "inverse-excess",
        Decimal("8"),
    )


def test_partial_sale_keeps_stop() -> None:
    lots = _lots([_holding("NVDA", "4", "100", "100")])
    after = refresh_lots(
        [_holding("NVDA", "1", "100", "95")],
        lots,
        {"NVDA": Decimal("9")},
        {},
        TODAY,
        SETTINGS,
    )
    assert after["NVDA"].stop_usd == Decimal("90")
    (action,) = _plan([_holding("NVDA", "1", "100", "89")], after)
    assert action.qty == Decimal("1")


def test_new_average_cost_resets_levels_but_keeps_first_seen() -> None:
    lots = _lots([_holding("NVDA", "2", "100", "100")], seen=date(2026, 11, 10))
    after = refresh_lots(
        [_holding("NVDA", "3", "110", "110")],
        lots,
        {"NVDA": Decimal("5")},
        {},
        TODAY,
        SETTINGS,
    )
    assert after["NVDA"].stop_usd == Decimal("100")
    assert after["NVDA"].first_seen == date(2026, 11, 10)


def test_sold_out_positions_leave_the_ledger() -> None:
    lots = _lots([_holding("NVDA", "2", "100", "100")])
    assert refresh_lots([], lots, {}, {}, TODAY, SETTINGS) == {}


def test_limit_price_below_quote() -> None:
    held = [_holding("NVDA", "2", "100", "80")]
    (action,) = _plan(held, _lots(held))
    assert action.limit_usd == Decimal("79.60")
    assert action.decision_id == "guard:stop:NVDA:2026-11-18"


def test_one_action_per_symbol_and_no_price_no_order() -> None:
    held = [_holding("SH", "5", "40", "30"), _holding("NVDA", "1", "100", None, "100")]
    lots = _lots(held, seen=date(2026, 11, 1))
    actions = _plan(held, lots, inverse={"SH"}, drawdown_halted=True)
    assert [(a.symbol, a.reason) for a in actions] == [("SH", "drawdown")]


def _with_plan(plan: tuple[str, str] | None, cost: str = "100") -> Lot:
    held = [_holding("NVDA", "2", cost, cost)]
    plans = {"NVDA": None if plan is None else (Decimal(plan[0]), Decimal(plan[1]))}
    return refresh_lots(held, {}, {"NVDA": Decimal("5")}, plans, TODAY, SETTINGS)[
        "NVDA"
    ]


def test_the_entry_plan_levels_replace_the_atr_levels() -> None:
    lot = _with_plan(("95", "112"))
    assert (lot.stop_usd, lot.take_usd) == (Decimal("95"), Decimal("112"))


def test_a_fill_outside_the_plan_falls_back_to_atr_levels() -> None:
    lot = _with_plan(("95", "112"), cost="94")
    assert (lot.stop_usd, lot.take_usd) == (Decimal("84"), Decimal("109"))


def test_no_plan_keeps_the_atr_levels() -> None:
    lot = _with_plan(None)
    assert (lot.stop_usd, lot.take_usd) == (Decimal("90"), Decimal("115"))


def test_the_core_etf_is_never_sold_here() -> None:
    held = [_holding("NVDA", "2", "100", "100"), _holding("SPYM", "9", "100", "50")]
    sells = plan_sells(
        held,
        _lots(held),
        inverse=(),
        drawdown_halted=True,
        today=TODAY,
        calendar=CALENDAR,
        settings=SETTINGS,
        core="SPYM",
    )
    assert [s.symbol for s in sells] == ["NVDA"]
