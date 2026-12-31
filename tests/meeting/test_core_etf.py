"""The weekly core ETF review: the rule, when it runs, and the queued order."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from core.settings import CoreEtfSettings
from mcp_servers.data.models import Bar, Bars, Unavailable
from meeting.config import (
    MeetingKindConfig,
    StageConfig,
    StageKind,
    UnsafeMeetingConfigError,
    validate_meeting_safety,
)
from meeting.core_etf import (
    CoreDecision,
    MarketTrend,
    may_choose_middle,
    review_due,
    suggested_weight,
)
from meeting.events import EventType
from meeting.store import CoreReview, QueuedOrderStatus
from tests.meeting.harness import BEFORE_OPEN, Harness, fake_llm, meeting_harness

CORE = CoreEtfSettings(enabled=True)
WEAK, MIDDLE, STRONG = Decimal("0.20"), Decimal("0.30"), Decimal("0.40")
OPEN = StageConfig(kind=StageKind.MANAGER_OPEN, roles=("manager",))
STAGE = StageConfig(
    kind=StageKind.CORE_ETF,
    roles=("bull_researcher", "bear_researcher", "portfolio_manager"),
)
CLOSE = StageConfig(kind=StageKind.MANAGER_CLOSE, roles=("manager",))


def _trend(gap: str, drop: str = "0") -> MarketTrend:
    return MarketTrend(100 * (1 + Decimal(gap)), Decimal(100), Decimal(drop))


def _review(day: date, target: Decimal = WEAK, *, reduce_only: bool = False) -> Any:
    return CoreReview(
        "m-0", day, reduce_only, target, target, "", Decimal(100), Decimal(100)
    )


@pytest.mark.parametrize(
    ("gap", "drop", "current", "wanted"),
    [
        ("0.03", "0", WEAK, STRONG),
        ("-0.03", "0", STRONG, WEAK),
        ("0.01", "0", STRONG, STRONG),
        ("-0.01", "0", Decimal(0), WEAK),
        ("0.03", "-0.08", WEAK, WEAK),
        ("-0.03", "-0.08", STRONG, WEAK),
        ("-0.03", "-0.08", Decimal(0), Decimal(0)),
    ],
)
def test_the_rule(gap: str, drop: str, current: Decimal, wanted: Decimal) -> None:
    assert suggested_weight(_trend(gap, drop), current, CORE) == wanted


def test_a_sharp_fall_never_raises_the_weight() -> None:
    fall = _trend("-0.03", "-0.08")
    assert not may_choose_middle(WEAK, WEAK, fall, CORE)
    assert may_choose_middle(WEAK, STRONG, fall, CORE)


def test_one_review_a_week_and_one_more_after_a_fall() -> None:
    monday = date(2026, 11, 16)
    calm, fall = _trend("0"), _trend("0", "-0.08")
    assert review_due(None, monday, calm, CORE)
    assert review_due(_review(monday), monday + timedelta(days=2), calm, CORE) is None
    assert review_due(_review(monday), monday + timedelta(days=7), calm, CORE)
    assert review_due(_review(monday), monday + timedelta(days=2), fall, CORE)
    again = _review(monday, reduce_only=True)
    assert review_due(again, monday + timedelta(days=1), fall, CORE) is None


class _Market:
    def __init__(self, closes: Sequence[int]) -> None:
        self.closes = closes

    async def bars(self, symbol: str, days: int) -> Bars | Unavailable:
        if not self.closes:
            return Unavailable(reason="down", source="yfinance")
        first = date(2026, 1, 1)
        return Bars(
            symbol=symbol,
            bars=tuple(
                Bar(
                    day=first + timedelta(days=i),
                    open_usd=Decimal(c),
                    high_usd=Decimal(c),
                    low_usd=Decimal(c),
                    close_usd=Decimal(c),
                    volume=1,
                )
                for i, c in enumerate(self.closes)
            ),
            as_of=datetime(2026, 11, 18, tzinfo=UTC),
            source="yfinance",
        )

    async def breadth(self) -> Unavailable:
        return Unavailable(reason="none", source="tradermonty")


UP = [100] * 214 + [110] * 6
FLAT = [100] * 220


def _setup(h: Harness) -> MeetingKindConfig:
    h.clock.set(BEFORE_OPEN)
    h.universe = h.universe.model_copy(update={"core": CORE})
    h.adapter.set_quote("SPYM", Decimal("80"))
    return h.meetings.meetings["premarket"].model_copy(
        update={"stages": (OPEN, STAGE, CLOSE)}
    )


async def _run(
    h: Harness, meeting_id: str, closes: Sequence[int], choice: CoreDecision
) -> Any:
    llm = fake_llm()
    llm.set_default(CoreDecision, lambda _: choice)
    ctx = h.context(meeting_id, "premarket", llm, kind_config=_setup(h))
    ctx.market = _Market(closes)  # type: ignore[assignment]
    events = await h.run(ctx, [])
    return llm, events


KEEP = CoreDecision(choice="suggested", reason="The rule is right.")


async def test_the_review_queues_the_rules_weight(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        llm, _ = await _run(h, "m-1", UP, KEEP)
        (order,) = await h.store.queued_orders("m-1")
        equity = (await h.readonly.get_account()).effective_equity_usd
        review = await h.store.latest_core_review()
        assert order.symbol == "SPYM"
        assert order.status is QueuedOrderStatus.QUEUED
        assert order.qty == equity * STRONG // 80
        assert review is not None
        assert (review.suggested_pct, review.target_pct) == (STRONG, STRONG)
        spoke = [c.role_id for c in llm.calls if c.symbol == "SPYM"]
        assert spoke == ["bull_researcher", "bear_researcher", "portfolio_manager"]


async def test_the_meeting_may_take_the_middle_only_with_a_reason(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await _run(h, "m-1", UP, CoreDecision(choice="middle", reason=" "))
        first = await h.store.latest_core_review()
        assert first is not None
        assert first.target_pct == STRONG
        h.clock.set(BEFORE_OPEN + timedelta(days=7))
    async with meeting_harness(tmp_path / "b") as h:
        await _run(h, "m-2", UP, CoreDecision(choice="middle", reason="Breadth."))
        second = await h.store.latest_core_review()
        assert second is not None
        assert (second.suggested_pct, second.target_pct) == (STRONG, MIDDLE)


async def test_later_the_same_week_nothing_is_discussed(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_core_review(_review(date(2026, 11, 16)), h.clock.now())
        h.adapter.set_quote("SPYM", Decimal("80"))
        llm, _ = await _run(h, "m-1", FLAT, KEEP)
        assert not [c for c in llm.calls if c.symbol == "SPYM"]
        # Nothing is held yet, so the missed buy of the last target is caught up.
        (order,) = await h.store.queued_orders("m-1")
        assert order.symbol == "SPYM"
        latest = await h.store.latest_core_review()
        assert latest is not None
        assert latest.meeting_id == "m-0"


async def test_no_bars_means_no_decision_and_another_try(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        _, events = await _run(h, "m-1", [], KEEP)
        assert await h.store.queued_orders("m-1") == []
        assert await h.store.latest_core_review() is None
        assert any(
            e.type is EventType.ERROR and "core ETF" in e.content["message"]
            for e in events
        )


async def test_the_stage_only_fits_right_after_the_opening(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        base = h.meetings.meetings["premarket"]

        def check(name: str, *stages: StageConfig) -> None:
            kind = base.model_copy(update={"stages": stages})
            validate_meeting_safety(
                h.meetings.model_copy(update={"meetings": {name: kind}}), h.roles
            )

        review = StageConfig(kind=StageKind.LIST_REVIEW, roles=("research_manager",))
        check("premarket", OPEN, STAGE, review, CLOSE)
        with pytest.raises(UnsafeMeetingConfigError, match="core_etf"):
            check("premarket", OPEN, review, STAGE, CLOSE)
        with pytest.raises(UnsafeMeetingConfigError, match="pre-market"):
            check("lite", OPEN, STAGE, CLOSE)
