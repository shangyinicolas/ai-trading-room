"""LLM spending by model and role."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from backend.costs import build_costs, window_start
from core.clock import NEW_YORK
from meeting.store import LlmUsageRow
from tests.backend.harness import running_backend


def _row(meeting: str, role: str, model: str, usd: str) -> LlmUsageRow:
    return LlmUsageRow(
        meeting_id=meeting,
        role_id=role,
        model=model,
        input_tokens=100,
        output_tokens=10,
        cache_read_tokens=5,
        cost_usd=Decimal(usd),
        cost_aud=Decimal(usd) * 2,
    )


def test_window_starts_at_new_york_midnight() -> None:
    today = date(2026, 12, 22)
    assert window_start("today", today) == datetime(2026, 12, 22, tzinfo=NEW_YORK)
    assert window_start("week", today) == datetime(2026, 12, 16, tzinfo=NEW_YORK)
    assert window_start("month", today) == datetime(2026, 12, 1, tzinfo=NEW_YORK)
    assert window_start("all", today) is None


def test_groups_by_model_and_role_per_meeting() -> None:
    rows = [
        _row("m1", "trader", "claude-sonnet-5-5", "0.30"),
        _row("m1", "trader", "claude-sonnet-5-5", "0.10"),
        _row("m2", "trader", "deepseek-v4-pro", "0.05"),
        _row("m2", "bull", "deepseek-flash", "0.01"),
    ]
    out = build_costs(
        "all",
        None,
        rows,
        providers={"claude-sonnet-5-5": "anthropic", "deepseek-v4-pro": "deepseek"},
        roles={"trader": ("Trader", "deepseek-v4-pro")},
        today_rows=rows[2:],
        month_rows=rows,
        daily_budget=Decimal(5),
        monthly_budget=None,
    )
    assert out.total_usd == "0.46"
    assert out.meetings == 2
    assert [m.model for m in out.models] == [
        "claude-sonnet-5-5",
        "deepseek-v4-pro",
        "deepseek-flash",
    ]
    sonnet = out.models[0]
    assert (sonnet.calls, sonnet.meetings, sonnet.per_meeting_usd) == (2, 1, "0.4000")
    assert sonnet.input_tokens == 200
    assert out.models[2].provider is None  # no longer priced
    trader = out.roles[0]
    assert (trader.display_name, trader.current_model) == ("Trader", "deepseek-v4-pro")
    assert [(e.model, e.per_meeting_usd) for e in trader.models] == [
        ("claude-sonnet-5-5", "0.4000"),
        ("deepseek-v4-pro", "0.0500"),
    ]
    bull = out.roles[1]
    assert (bull.display_name, bull.current_model) == ("bull", None)
    assert out.today_usd == "0.06"
    assert out.daily_budget_usd == "5"
    assert out.monthly_budget_usd is None


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        assert (await client.get("/api/costs")).status_code == 401


async def test_window_filters_old_calls(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.services.store
        now = backend.meeting.clock.now()
        for at, usd in ((now, "0.20"), (now - timedelta(days=40), "1.00")):
            await store.record_llm_usage(
                meeting_id=f"m{usd}",
                role_id="trader",
                model="claude-sonnet-5-5",
                input_tokens=1,
                output_tokens=1,
                cache_read_tokens=0,
                cost_usd=Decimal(usd),
                cost_aud=Decimal(usd),
                at=at.astimezone(UTC),
            )
        client = await backend.logged_in()
        week = (await client.get("/api/costs?window=week")).json()
        everything = (await client.get("/api/costs?window=all")).json()
        bad = await client.get("/api/costs?window=year")
        await client.aclose()
    assert Decimal(week["total_usd"]) == Decimal("0.20")
    assert week["models"][0]["model"] == "claude-sonnet-5-5"
    assert Decimal(everything["total_usd"]) == Decimal("1.20")
    assert everything["since"] is None
    assert bad.status_code == 422
