"""The strategy library ranking in the briefing of roles with the skill."""

from datetime import UTC, datetime
from pathlib import Path

from meeting.config import RolesConfig
from meeting.strategy_board import GUIDANCE, strategy_board_line
from strategylab.models import StrategyLabSnapshot
from strategylab.ranking import rank
from tests.meeting.harness import Harness, fake_llm, meeting_harness
from tests.strategylab.test_ranking import LIMITS, info, stats

AT = datetime(2026, 12, 22, 22, 10, tzinfo=UTC)


def snapshot() -> StrategyLabSnapshot:
    empty = stats(days=0, matured=0, hit_rate=None, total=None, score=None)
    return StrategyLabSnapshot(
        computed_at=AT,
        price_source="test",
        cost_bps=10,
        hit_horizon_days=5,
        min_live_days=40,
        min_entries=20,
        demote_hit_rate=0.45,
        symbols=["AAA"],
        skipped_symbols=[],
        strategies=rank(
            [
                (info("supertrend"), stats(), stats(total=0.123, hit_rate=0.6)),
                (info("macd"), stats(total=0.05), empty),
            ],
            LIMITS,
        ),
    )


def _with_skill(h: Harness, role_id: str) -> RolesConfig:
    roles = [
        r.model_copy(update={"skills": (*r.skills, "strategy-library")})
        if r.id == role_id
        else r
        for r in h.roles.roles
    ]
    return h.roles.model_copy(update={"roles": tuple(roles)})


async def line(tmp_path: Path, role_id: str, *, skill: bool, saved: bool) -> str:
    async with meeting_harness(tmp_path) as h:
        if saved:
            await h.store.save_strategy_snapshot(AT, snapshot().model_dump(mode="json"))
        ctx = h.context("m", "premarket", fake_llm())
        if skill:
            ctx.roles = _with_skill(h, role_id)
        return await strategy_board_line(ctx, role_id)


async def test_ranking_for_a_role_with_the_skill(tmp_path: Path) -> None:
    text = await line(tmp_path, "news_analyst", skill=True, saved=True)
    rows = text.splitlines()
    assert rows[0].startswith("Strategy library ranking (shadow ledger computed ")
    assert "2026-12-22 17:10" in rows[0]
    assert rows[1].startswith("1. supertrend (trend, active): live 60 sessions")
    assert "return +12.3%" in rows[1]
    assert "60% of 25 entries" in rows[1]
    assert rows[2].startswith("2. macd (trend, trial, backtest only): backtest")
    assert rows[3] == GUIDANCE


async def test_nothing_without_the_skill(tmp_path: Path) -> None:
    assert await line(tmp_path, "news_analyst", skill=False, saved=True) == ""


async def test_nothing_without_a_snapshot(tmp_path: Path) -> None:
    assert await line(tmp_path, "news_analyst", skill=True, saved=False) == ""


async def test_unreadable_snapshot_is_skipped(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_strategy_snapshot(AT, {"old": "shape"})
        ctx = h.context("m", "premarket", fake_llm())
        ctx.roles = _with_skill(h, "news_analyst")
        assert await strategy_board_line(ctx, "news_analyst") == ""


async def test_unknown_role_gets_nothing(tmp_path: Path) -> None:
    assert await line(tmp_path, "nobody", skill=False, saved=True) == ""
