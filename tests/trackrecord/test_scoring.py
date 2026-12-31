from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from trackrecord.models import Call, CallKind, HorizonStats, TrackRecord
from trackrecord.scoring import score, wilson

NY = "America/New_York"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=ZoneInfo("UTC"))
INDEX = pd.bdate_range("2026-11-02", periods=30, tz=NY)
T0 = datetime(2026, 11, 2, 12, 0, tzinfo=ZoneInfo("UTC"))


def _prices() -> pd.DataFrame:
    n = pd.Series(range(len(INDEX)), index=INDEX, dtype=float)
    return pd.DataFrame(
        {
            "SPY": 100 * 1.001**n,
            "UP": 100 * 1.01**n,
            "DOWN": 100 * 0.99**n,
            "FLAT": 100.0 + 0 * n,
        }
    )


opens = _prices()


def day(i: int) -> date:
    return date.fromisoformat(str(INDEX.strftime("%Y-%m-%d")[i]))


def call(
    role: str,
    symbol: str,
    entry_day: date,
    signal: str,
    made_at: datetime = T0,
) -> Call:
    return Call(
        call_id=f"{role}-{symbol}-{entry_day}-{made_at.isoformat()}",
        meeting_id=f"m-{entry_day}",
        role_id=role,
        symbol=symbol,
        kind=CallKind.TRADER if role == "trader" else CallKind.ANALYST,
        made_at=made_at,
        entry_day=entry_day,
        label="x",
        signal=Decimal(signal),
        detail={},
    )


def stats(rec: TrackRecord, role: str, horizon: int) -> HorizonStats:
    r = next(r for r in rec.roles if r.role_id == role)
    return next(h for h in r.horizons if h.horizon_days == horizon)


def test_bullish_on_rising_symbol_hits():
    rec = score([call("technical_analyst", "UP", day(0), "1")], opens, computed_at=NOW)
    h5 = stats(rec, "technical_analyst", 5)
    assert (h5.matured, h5.directional, h5.hits) == (1, 1, 1)
    assert h5.mean_bull_rel == pytest.approx(1.01**5 - 1.001**5)
    assert h5.enough is False


def test_immature_horizon_is_not_scored_but_shorter_ones_are():
    rec = score([call("news_analyst", "UP", day(25), "1")], opens, computed_at=NOW)
    assert stats(rec, "news_analyst", 1).matured == 1
    assert stats(rec, "news_analyst", 20).matured == 0
    assert stats(rec, "news_analyst", 20).hit_rate is None


def test_latest_call_per_day_wins():
    early = call("trader", "DOWN", day(0), "1", made_at=T0)
    late = call("trader", "DOWN", day(0), "-1", made_at=T0 + timedelta(minutes=30))
    assert stats(score([early, late], opens, computed_at=NOW), "trader", 1).hits == 1


def test_spy_call_uses_absolute_return():
    rec = score([call("trader", "SPY", day(0), "1")], opens, computed_at=NOW)
    outcome = rec.roles[0].symbols[0].outcomes[0]
    assert outcome.relative == [None, None, None]
    assert stats(rec, "trader", 1).hits == 1


def test_neutral_calls_are_matured_but_not_directional():
    h1 = stats(
        score(
            [call("fundamentals_analyst", "FLAT", day(0), "0")], opens, computed_at=NOW
        ),
        "fundamentals_analyst",
        1,
    )
    assert (h1.matured, h1.directional, h1.hit_rate) == (1, 0, None)


def test_ic_positive_when_ranking_matches_returns():
    calls = [
        call("technical_analyst", s, day(d), v)
        for d in range(0, 20)
        for s, v in (("UP", "1"), ("FLAT", "0"), ("DOWN", "-1"))
    ]
    h5 = stats(score(calls, opens, computed_at=NOW), "technical_analyst", 5)
    assert h5.ic == pytest.approx(1.0)
    assert h5.enough is True


def test_ic_needs_three_symbols_a_day():
    calls = [
        call("technical_analyst", s, day(0), v)
        for s, v in (("UP", "1"), ("DOWN", "-1"))
    ]
    assert (
        stats(score(calls, opens, computed_at=NOW), "technical_analyst", 1).ic is None
    )


def test_no_matured_rows_gives_empty_stats_without_raising():
    rec = score([call("trader", "UP", day(29), "1")], opens, computed_at=NOW)
    h = stats(rec, "trader", 1)
    assert (h.matured, h.directional, h.hits) == (0, 0, 0)
    assert h.hit_rate is None
    assert h.mean_bull_rel is None
    assert h.ic is None
    assert rec.roles[0].symbols[0].outcomes[0].returns == [None, None, None]


def test_no_calls_gives_empty_record():
    rec = score([], opens, computed_at=NOW, skipped_symbols=["ZZZ"])
    assert rec.roles == []
    assert rec.skipped_symbols == ["ZZZ"]


def test_bear_stats_and_spread():
    calls = [
        call("trader", "UP", day(0), "1"),
        call("trader", "DOWN", day(0), "-1"),
    ]
    h1 = stats(score(calls, opens, computed_at=NOW), "trader", 1)
    assert h1.hits == 2
    assert h1.mean_bear_rel == pytest.approx(0.99 - 1 - 0.001)
    assert h1.mean_bull_rel is not None
    assert h1.mean_bear_rel is not None
    assert h1.spread == pytest.approx(h1.mean_bull_rel - h1.mean_bear_rel)


def test_round_trips_through_json_and_orders_roles():
    calls = [
        call("trader", "UP", day(0), "1"),
        call("technical_analyst", "UP", day(0), "1"),
        call("technical_analyst", "DOWN", day(0), "-1"),
    ]
    rec = score(calls, opens, computed_at=NOW)
    assert [r.role_id for r in rec.roles] == ["technical_analyst", "trader"]
    assert [s.symbol for s in rec.roles[0].symbols] == ["DOWN", "UP"]
    assert rec.roles[0].symbols[0].horizons[0].ic is None
    assert TrackRecord.model_validate(rec.model_dump(mode="json")) == rec
    assert rec.horizons == [1, 5, 20]


def test_return_exactly_zero_is_a_miss():
    rec = score([call("trader", "FLAT", day(0), "1")], opens, computed_at=NOW)
    h1 = stats(rec, "trader", 1)
    assert (h1.directional, h1.hits) == (1, 0)
    flat_spy = opens.assign(SPY=100.0)
    rec = score([call("trader", "SPY", day(0), "1")], flat_spy, computed_at=NOW)
    assert stats(rec, "trader", 1).hits == 0


def test_outcomes_are_newest_first():
    calls = [
        call("trader", "UP", day(0), "1", made_at=T0),
        call("trader", "UP", day(3), "1", made_at=T0 + timedelta(days=3)),
    ]
    outcomes = score(calls, opens, computed_at=NOW).roles[0].symbols[0].outcomes
    assert [o.entry_day for o in outcomes] == [day(3), day(0)]


def test_missing_exit_bar_is_not_matured():
    gapped = opens.copy()
    gapped.loc[INDEX[1], "UP"] = float("nan")
    rec = score([call("news_analyst", "UP", day(0), "1")], gapped, computed_at=NOW)
    assert stats(rec, "news_analyst", 1).matured == 0
    assert stats(rec, "news_analyst", 5).matured == 1


def test_missing_entry_bar_is_not_matured():
    gapped = opens.copy()
    gapped.loc[INDEX[1], "UP"] = float("nan")
    rec = score([call("news_analyst", "UP", day(1), "1")], gapped, computed_at=NOW)
    assert stats(rec, "news_analyst", 1).matured == 0
    assert stats(rec, "news_analyst", 5).matured == 0


def test_wilson_interval():
    low, high = wilson(7, 10)  # pyright: ignore[reportGeneralTypeIssues]
    assert (low, high) == pytest.approx((0.397, 0.892), abs=1e-3)
    assert wilson(0, 0) is None
    for hits, n in [(0, 5), (5, 5), (1, 1)]:
        interval = wilson(hits, n)
        assert interval is not None
        assert 0.0 <= interval[0] <= interval[1] <= 1.0


def test_stats_carry_interval():
    rec = score([call("technical_analyst", "UP", day(0), "1")], opens, computed_at=NOW)
    h5 = stats(rec, "technical_analyst", 5)
    assert h5.hit_low == pytest.approx(wilson(1, 1)[0])  # pyright: ignore[reportOptionalSubscript]
    assert h5.hit_high == pytest.approx(wilson(1, 1)[1])  # pyright: ignore[reportOptionalSubscript]
    late = score(
        [call("technical_analyst", "UP", day(25), "1")], opens, computed_at=NOW
    )
    empty = stats(late, "technical_analyst", 20)
    assert empty.hit_low is None
    assert empty.hit_high is None


def _outcome(rec: TrackRecord, role: str):
    r = next(r for r in rec.roles if r.role_id == role)
    return r.symbols[0].outcomes[0]


def test_status_pending_when_exit_not_reached():
    rec = score([call("news_analyst", "UP", day(29), "1")], opens, computed_at=NOW)
    assert _outcome(rec, "news_analyst").status == ["pending", "pending", "pending"]


def test_status_missing_when_bar_gap():
    gapped = opens.copy()
    gapped.loc[INDEX[1], "UP"] = float("nan")
    rec = score([call("news_analyst", "UP", day(0), "1")], gapped, computed_at=NOW)
    assert _outcome(rec, "news_analyst").status == ["missing", "scored", "scored"]


def test_status_pending_for_future_entry_day():
    future = day(29) + timedelta(days=3)
    rec = score([call("news_analyst", "UP", future, "1")], opens, computed_at=NOW)
    assert _outcome(rec, "news_analyst").status == ["pending", "pending", "pending"]


def test_period_bounds():
    calls = [
        call("news_analyst", "UP", day(3), "1"),
        call("trader", "UP", day(0), "1"),
        call("news_analyst", "DOWN", day(7), "-1"),
    ]
    rec = score(calls, opens, computed_at=NOW)
    assert (rec.first_entry_day, rec.last_entry_day) == (day(0), day(7))
    empty = score([], opens, computed_at=NOW)
    assert empty.first_entry_day is None
    assert empty.last_entry_day is None


def test_old_snapshot_still_validates():
    rec = score([call("news_analyst", "UP", day(0), "1")], opens, computed_at=NOW)
    data = rec.model_dump(mode="json")
    data.pop("first_entry_day")
    data.pop("last_entry_day")
    for role in data["roles"]:
        for h in role["horizons"]:
            h.pop("hit_low")
            h.pop("hit_high")
        for s in role["symbols"]:
            for h in s["horizons"]:
                h.pop("hit_low")
                h.pop("hit_high")
            for o in s["outcomes"]:
                o.pop("status")
    old = TrackRecord.model_validate(data)
    assert old.first_entry_day is None
    assert old.roles[0].symbols[0].outcomes[0].status == []
    assert old.roles[0].horizons[0].hit_low is None


def test_an_index_etf_is_judged_on_its_own_move():
    n = pd.Series(range(len(INDEX)), index=INDEX, dtype=float)
    slow = opens.assign(QQQ=100 * 1.0005**n)
    calls = [call("technical_analyst", "QQQ", day(0), "1")]
    relative = score(calls, slow, computed_at=NOW)
    assert stats(relative, "technical_analyst", 1).hits == 0
    absolute = score(calls, slow, computed_at=NOW, absolute_symbols={"QQQ"})
    assert stats(absolute, "technical_analyst", 1).hits == 1
    outcome = absolute.roles[0].symbols[0].outcomes[0]
    assert outcome.relative[0] is None
    assert outcome.returns[0] == pytest.approx(0.0005)
