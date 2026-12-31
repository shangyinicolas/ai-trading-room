"""The coach's weekly material is built from the store and the broker."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from core.settings import load_example_settings
from meeting.broker_gateway import AccountInfo, PositionInfo
from meeting.config import RolesConfig
from meeting.demo import CONFIG_DIR
from meeting.events import EventType
from meeting.store import MeetingRecord, MeetingStatus, MeetingStore
from reflection.material import build_material, interview_excerpt, rebalance_rule
from trackrecord.models import (
    CallOutcome,
    HorizonStats,
    RoleRecord,
    SymbolRecord,
    TrackRecord,
)

NOW = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)
SINCE = NOW - timedelta(days=7)
ROLES = load_example_settings(RolesConfig, "roles", CONFIG_DIR)


class Broker:
    def __init__(self, *, fail: bool = False, fills_fail: bool = False) -> None:
        self.fail = fail
        self.fills_fail = fills_fail

    async def get_quote(self, symbol: str) -> Decimal | None:
        if self.fail:
            raise RuntimeError("broker down")
        return Decimal("123.45")

    async def get_orders(self) -> list[dict[str, Any]]:
        if self.fail:
            raise RuntimeError("broker down")
        return [
            {
                "order_id": "o-old",
                "decision_id": "m-0:NVDA",
                "symbol": "NVDA",
                "side": "buy",
                "qty": "10",
                "limit_price_usd": "100",
                "status": "filled",
                "source": "meeting",
                "created_at": (NOW - timedelta(days=30)).isoformat(),
            },
            {
                "order_id": "o-1",
                "decision_id": "m-1:NVDA",
                "symbol": "NVDA",
                "side": "sell",
                "qty": "3",
                "limit_price_usd": "89",
                "status": "filled",
                "source": "stop_loss",
                "created_at": (NOW - timedelta(days=1)).isoformat(),
            },
        ]

    async def get_fills(self) -> list[dict[str, Any]]:
        if self.fail or self.fills_fail:
            raise RuntimeError("no fills tool")
        return [
            {
                "order_id": "o-1",
                "symbol": "NVDA",
                "side": "sell",
                "qty": "3",
                "price_usd": "90",
                "filled_at": (NOW - timedelta(days=1)).isoformat(),
            },
            {
                "order_id": "o-old",
                "symbol": "NVDA",
                "side": "buy",
                "qty": "10",
                "price_usd": "100",
                "filled_at": (NOW - timedelta(days=30)).isoformat(),
            },
        ]

    async def get_account(self) -> AccountInfo:
        if self.fail:
            raise RuntimeError("broker down")
        return AccountInfo(
            cash_usd=Decimal(9370),
            equity_usd=Decimal(10000),
            effective_equity_usd=Decimal(10000),
            positions=(
                PositionInfo(
                    symbol="NVDA",
                    qty=Decimal(7),
                    avg_cost_usd=Decimal(100),
                    price_usd=Decimal(90),
                    weight_pct=Decimal("0.063"),
                ),
            ),
        )


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


async def _meeting(
    store: MeetingStore,
    meeting_id: str,
    *,
    status: MeetingStatus = MeetingStatus.FINISHED,
    speeches: int = 2,
    length: int = 50,
) -> None:
    started = NOW - timedelta(days=2)
    await store.create_meeting(
        MeetingRecord(
            meeting_id=meeting_id,
            kind="premarket",
            trigger="manual",
            symbols=("NVDA",),
            status=MeetingStatus.RUNNING,
            started_at=started,
            ended_at=None,
        )
    )
    for i in range(speeches):
        await store.append_event(
            meeting_id=meeting_id,
            at=started,
            sender="news_analyst" if i % 2 == 0 else "trader",
            type=EventType.SPEECH,
            symbol="NVDA",
            decision_id=None,
            parent_seq=None,
            content={"text": f"speech {i} " + "x" * length},
        )
    await store.save_decision(
        decision_id=f"{meeting_id}:NVDA",
        meeting_id=meeting_id,
        symbol="NVDA",
        content={
            "final": {
                "symbol": "NVDA",
                "rating": "Sell",
                "target_weight_pct": "0",
                "rationale": "Rumour of export ban.",
                "confidence": "medium",
            }
        },
        at=started,
    )
    await store.save_attendance_review(
        meeting_id,
        "premarket",
        {"summary": "News analyst was useful.", "next_invites": ["news_analyst"]},
        started,
    )
    if status is not MeetingStatus.RUNNING:
        await store.set_meeting_status(meeting_id, status, started)


async def test_no_meetings_is_empty(store: MeetingStore) -> None:
    material = await build_material(store, Broker(), ROLES, since=SINCE)
    assert material.meeting_ids == ()


async def test_includes_decision_review_and_costs(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    await store.record_llm_usage(
        meeting_id="m-1",
        role_id="news_analyst",
        model="claude-haiku-5-5",
        input_tokens=1,
        output_tokens=1,
        cache_read_tokens=0,
        cost_usd=Decimal("0.42"),
        cost_aud=Decimal("0.6"),
        at=NOW - timedelta(days=2),
    )
    material = await build_material(store, Broker(), ROLES, since=SINCE)
    assert material.meeting_ids == ("m-1",)
    text = material.text
    assert "Sell" in text
    assert "Rumour of export ban." in text
    assert "News analyst was useful." in text
    assert "0.42" in text
    assert "stop_loss" in text
    assert "123.45" in text
    assert "speech 0" in text
    assert not material.truncated


async def test_orders_come_with_fills_and_realised_result(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, rebalance_min_delta=Decimal("0.02")
    )
    text = material.text
    assert "NVDA sell 3 limit 89: filled (source stop_loss, decision m-1:NVDA)" in text
    assert "fill 3 @ 90" in text
    assert "realised loss -30.00 USD (-10.0% vs average cost 100.00)" in text
    assert "o-old" not in text
    assert "buy 10" not in text
    assert "at least 2% of equity" in text
    assert "NVDA: 7 shares, average cost 100.00, price 90.00, 6.3% of equity" in text
    assert "target weight 0% (a target, not a trade)" in text


def test_the_rebalance_rule_keeps_a_fractional_percent() -> None:
    assert "at least 0.5% of equity" in rebalance_rule(Decimal("0.005"))


async def test_missing_fills_is_one_line_and_orders_still_show(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    material = await build_material(store, Broker(fills_fail=True), ROLES, since=SINCE)
    assert "fills unavailable: no fills tool" in material.text
    assert "NVDA sell 3 limit 89" in material.text
    assert "6.3% of equity" in material.text


async def test_running_and_old_meetings_are_skipped(store: MeetingStore) -> None:
    await _meeting(store, "m-run", status=MeetingStatus.RUNNING)
    material = await build_material(store, Broker(), ROLES, since=SINCE)
    assert material.meeting_ids == ()
    await _meeting(store, "m-old")
    later = await build_material(store, Broker(), ROLES, since=NOW)
    assert later.meeting_ids == ()


async def test_cap_truncates(store: MeetingStore) -> None:
    for i in range(4):
        await _meeting(store, f"m-{i}", speeches=20, length=400)
    material = await build_material(store, Broker(), ROLES, since=SINCE, cap=5_000)
    assert len(material.text) <= 5_000
    assert material.truncated
    assert "(material truncated)" in material.text


async def test_broker_error_is_noted(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    material = await build_material(store, Broker(fail=True), ROLES, since=SINCE)
    assert "broker" in material.text.lower()
    assert material.meeting_ids == ("m-1",)


async def test_excerpt_only_that_role(store: MeetingStore) -> None:
    await _meeting(store, "m-1", speeches=4)
    text = await interview_excerpt(store, "m-1", "news_analyst", Broker())
    assert "speech 0" in text
    assert "speech 2" in text
    assert "speech 1" not in text
    assert "Sell" in text
    assert len(text) <= 8_000


async def test_excerpt_shows_the_meeting_orders_and_marks_hindsight(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    text = await interview_excerpt(store, "m-1", "news_analyst", Broker())
    orders = text.index("## Orders placed from this meeting's decisions")
    after = text.index("## After the fact: prices now")
    assert orders < text.index("NVDA sell 3 limit 89") < after
    assert "realised loss -30.00 USD" in text
    assert "o-old" not in text
    assert "buy 10" not in text
    assert "123.45" in text[after:]
    assert "## Prices now" not in text


async def test_gateway_lists_orders(tmp_path: Path) -> None:
    from tests.meeting.harness import meeting_harness

    async with meeting_harness(tmp_path) as h:
        assert await h.readonly.get_orders() == []


async def _say(
    store: MeetingStore,
    meeting_id: str,
    text: str,
    *,
    mention: str | None,
    answer_from: str | None = None,
    confirm: bool = False,
    symbol: str | None = "NVDA",
) -> None:
    content: dict[str, Any] = {"text": text, "mention": mention}
    if confirm:
        content["confirm"] = {"source_seq": 1, "accept": True}
    event, _ = await store.append_event(
        meeting_id=meeting_id,
        at=NOW - timedelta(days=2),
        sender="user",
        type=EventType.USER_MESSAGE,
        symbol=symbol,
        decision_id=None,
        parent_seq=None,
        content=content,
    )
    if answer_from is not None:
        await store.append_event(
            meeting_id=meeting_id,
            at=NOW - timedelta(days=2),
            sender=answer_from,
            type=EventType.SPEECH,
            symbol=symbol,
            decision_id=None,
            parent_seq=event.seq,
            content={"text": "Fair point, I was too bullish."},
        )


async def test_user_feedback_is_off_unless_asked_for(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "why so bullish?", mention="trader")
    material = await build_material(store, Broker(), ROLES, since=SINCE)
    assert "User feedback" not in material.text
    assert material.feedback == ()


async def test_an_at_message_and_the_answer_reach_the_coach(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "why so bullish?", mention="Trader", answer_from="trader")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, feedback_limit=30, coach="coach"
    )
    assert "## User feedback" in material.text
    assert '[meeting m-1 NVDA] user -> trader: "why so bullish?"' in material.text
    assert 'trader answered: "Fair point, I was too bullish."' in material.text
    assert material.feedback_roles == ("trader",)


async def test_a_role_that_did_not_answer_is_noted(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "hello?", mention="trader")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, feedback_limit=30, coach="coach"
    )
    assert "trader did not answer" in material.text


async def test_only_at_messages_to_a_real_role_are_feedback(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "just a note", mention=None)
    await _say(store, "m-1", "Confirm the change", mention="trader", confirm=True)
    await _say(store, "m-1", "who are you", mention="nobody")
    await _say(store, "m-1", "coach, listen", mention="coach")
    await _say(store, "m-1", "execution, status", mention="execution")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, feedback_limit=30, coach="coach"
    )
    assert material.feedback == ()
    assert "User feedback" not in material.text


async def test_the_newest_messages_win_the_limit_and_most_pushed_role_is_first(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "first", mention="news_analyst")
    await _say(store, "m-1", "second", mention="trader")
    await _say(store, "m-1", "third", mention="trader")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, feedback_limit=2, coach="coach"
    )
    assert [f.text for f in material.feedback] == ["second", "third"]
    assert material.feedback_roles == ("trader",)
    assert '"first"' not in material.text


async def test_feedback_survives_truncation_of_old_meetings(
    store: MeetingStore,
) -> None:
    for n in range(6):
        await _meeting(store, f"m-{n}", speeches=20, length=300)
    await _say(store, "m-5", "you ignored the export ban", mention="trader")
    material = await build_material(
        store,
        Broker(),
        ROLES,
        since=SINCE,
        cap=9_000,
        feedback_limit=30,
        coach="coach",
    )
    assert material.truncated
    assert "you ignored the export ban" in material.text


async def test_the_interview_shows_what_the_user_said_to_that_role(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    await _say(store, "m-1", "why so bullish?", mention="trader", answer_from="trader")
    await _say(store, "m-1", "and you?", mention="news_analyst")
    material = await build_material(
        store, Broker(), ROLES, since=SINCE, feedback_limit=30, coach="coach"
    )
    text = await interview_excerpt(store, "m-1", "trader", None, material.feedback)
    assert "## What the user said to you in this meeting" in text
    assert 'user: "why so bullish?"' in text
    assert "and you?" not in text
    plain = await interview_excerpt(store, "m-1", "trader", None)
    assert "What the user said" not in plain


def _stats(days: int, rate: float | None) -> HorizonStats:
    return HorizonStats(
        horizon_days=days,
        matured=10,
        directional=8,
        hits=5,
        hit_rate=rate,
        mean_bull_rel=None,
        mean_bear_rel=None,
        spread=None,
        ic=None,
        enough=False,
        hit_low=None if rate is None else 0.30,
        hit_high=None if rate is None else 0.80,
    )


def _absolute(relative: float | None) -> float | None:
    return None if relative is None else relative - 0.005


def _outcome(
    meeting_id: str,
    signal: float,
    rel1: float | None,
    rel5: float | None = 0.01,
    *,
    status1: str = "scored",
) -> CallOutcome:
    return CallOutcome(
        meeting_id=meeting_id,
        made_at=NOW - timedelta(days=3),
        entry_day=(NOW - timedelta(days=3)).date(),
        label="Buy" if signal >= 0 else "Sell",
        signal=signal,
        returns=[_absolute(rel1), _absolute(rel5)],
        relative=[rel1, rel5],
        status=[status1, "scored" if rel5 is not None else "pending"],
    )


async def _save_record(store: MeetingStore, outcomes: list[CallOutcome]) -> None:
    record = TrackRecord(
        computed_at=NOW,
        price_source="test",
        horizons=[1, 5],
        min_sample=20,
        roles=[
            RoleRecord(
                role_id="trader",
                kind="trader",
                calls=len(outcomes),
                horizons=[_stats(1, 0.55), _stats(5, None)],
                symbols=[
                    SymbolRecord(
                        symbol="NVDA",
                        calls=len(outcomes),
                        horizons=[],
                        outcomes=outcomes,
                    )
                ],
            )
        ],
        skipped_symbols=[],
    )
    await store.save_track_record(NOW, record.model_dump(mode="json"))


async def test_track_record_orders_wrong_first_and_skips_unmatured(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    await _save_record(
        store,
        [
            _outcome("r-small", 0.2, 0.02),
            _outcome("w-small", 0.3, -0.01),
            _outcome("r-big", 0.9, 0.03),
            _outcome("w-big", -0.8, 0.04),
            _outcome("neutral", 0.0, 0.05),
            _outcome("pending", 0.9, None, None, status1="pending"),
        ],
    )
    text = (await build_material(store, Broker(), ROLES, since=SINCE)).text
    assert "## Track record" in text
    assert "trader: 6 calls, 1d hit rate 55% (30-80%) over 8 directional" in text
    assert "5d hit rate n/a" in text
    order = [
        text.index(f"[meeting {m}]")
        for m in ("w-big", "w-small", "r-big", "r-small", "neutral")
    ]
    assert order == sorted(order)
    assert "[meeting pending]" not in text
    line = next(x for x in text.splitlines() if "[meeting w-big]" in x)
    assert (
        "trader NVDA Sell (signal -0.80): 1d abs +3.5%, vs SPY +4.0% wrong, "
        "5d abs +0.5%, vs SPY +1.0% wrong"
    ) in line
    assert "below the minimum sample of 20: not a conclusion" in text


async def test_an_index_etf_call_shows_its_own_move(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    qqq = CallOutcome(
        meeting_id="q-1",
        made_at=NOW - timedelta(days=3),
        entry_day=(NOW - timedelta(days=3)).date(),
        label="bearish",
        signal=-0.92,
        returns=[0.004, -0.02],
        relative=[None, None],
        status=["scored", "scored"],
    )
    await _save_record(store, [qqq])
    text = (await build_material(store, Broker(), ROLES, since=SINCE)).text
    line = next(x for x in text.splitlines() if "[meeting q-1]" in x)
    assert "1d abs +0.4% (index ETF, judged on its own move) wrong" in line
    assert "5d abs -2.0% (index ETF, judged on its own move) right" in line


async def test_track_record_lists_at_most_thirty_calls(store: MeetingStore) -> None:
    await _meeting(store, "m-1")
    await _save_record(
        store, [_outcome(f"c-{i:02d}", 0.1 + i / 100, 0.01) for i in range(40)]
    )
    text = (await build_material(store, Broker(), ROLES, since=SINCE)).text
    assert text.count("[meeting c-") == 30
    assert "[meeting c-39]" in text
    assert "[meeting c-09]" not in text


@pytest.mark.parametrize("content", [None, {"bogus": 1}])
async def test_track_record_missing_or_invalid(
    store: MeetingStore, content: dict[str, Any] | None
) -> None:
    await _meeting(store, "m-1")
    if content is not None:
        await store.save_track_record(NOW, content)
    text = (await build_material(store, Broker(), ROLES, since=SINCE)).text
    assert "No track record yet." in text


async def test_track_record_malformed_snapshot_falls_back(
    store: MeetingStore,
) -> None:
    await _meeting(store, "m-1")
    bad = _outcome("bad", 0.5, 0.02).model_copy(update={"relative": []})
    await _save_record(store, [bad])
    text = (await build_material(store, Broker(), ROLES, since=SINCE)).text
    assert "No track record yet." in text
    assert "[meeting bad]" not in text


async def test_track_record_survives_truncation(store: MeetingStore) -> None:
    for n in range(6):
        await _meeting(store, f"m-{n}", speeches=20, length=300)
    await _save_record(store, [_outcome("w-big", -0.8, 0.04)])
    material = await build_material(store, Broker(), ROLES, since=SINCE, cap=9_000)
    assert material.truncated
    assert "[meeting w-big]" in material.text
