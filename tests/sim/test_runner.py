"""The whole system over simulated days."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from core.settings import UniverseSettings
from sim.history import synthetic_history
from sim.runner import SimConfig, simulate

UNIVERSE = UniverseSettings.model_validate(
    {
        "etfs": {
            "SPY": {"group": "index"},
            "QQQ": {"group": "index"},
            "XLK": {"group": "sector", "name": "Technology"},
            "XLE": {"group": "sector", "name": "Energy"},
            "TLT": {"group": "haven"},
            "GLD": {"group": "haven"},
        },
        "stocks": {
            "AAA": {"sector": "XLK"},
            "BBB": {"sector": "XLK"},
            "CCC": {"sector": "XLE"},
            "DDD": {"sector": "XLE"},
        },
        "inverse_etfs": {"SH": "SPY"},
    }
)
HISTORY = synthetic_history(
    [*UNIVERSE.list_pool(), "SH"], date(2026, 6, 1), 75, seed=11
)


async def test_five_days_trade_and_hold_invariants(tmp_path: Path) -> None:
    report = await simulate(HISTORY, SimConfig(days=5), tmp_path, universe=UNIVERSE)
    assert len(report.days) == 5
    assert report.violations == []
    orders = [o for day in report.days for o in day.orders]
    assert any(o.side == "buy" for o in orders)
    assert sum(len(day.fills) for day in report.days) >= 1
    assert all(day.meetings for day in report.days)
    assert all(m.status == "finished" for day in report.days for m in day.meetings)
    assert not [o for o in orders if o.status in {"submitting", "submitted"}]
    markdown = report.to_markdown()
    assert "Violations: none" in markdown
    assert str(report.days[0].day) in markdown


async def test_chaos_keeps_invariants(tmp_path: Path) -> None:
    report = await simulate(
        HISTORY,
        SimConfig(days=3, chaos=0.2, seed=5),
        tmp_path,
        universe=UNIVERSE,
    )
    assert report.violations == []
    assert sum(day.errors for day in report.days) > 0  # chaos showed up


async def test_stuck_meeting_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sim import rule_llm

    async def hang(*args: object, **kwargs: object) -> object:
        await asyncio.sleep(3600)
        raise AssertionError

    monkeypatch.setattr(rule_llm.RuleLlm, "speak", hang)
    report = await simulate(
        HISTORY, SimConfig(days=1, wait_timeout_s=2), tmp_path, universe=UNIVERSE
    )
    assert any("did not finish" in v for v in report.violations)


async def test_sim_meeting_cards_do_not_flag_servers_the_sim_never_starts(
    tmp_path: Path,
) -> None:
    await simulate(HISTORY, SimConfig(days=1), tmp_path, universe=UNIVERSE)
    with sqlite3.connect(tmp_path / "meetings.db") as db:
        rows = db.execute(
            "select content_json from events where type = 'data_status'"
        ).fetchall()
    meeting_cards = [
        card for (raw,) in rows if (card := json.loads(raw))["scope"] == "meeting"
    ]
    assert meeting_cards
    for card in meeting_cards:
        servers = next(i for i in card["items"] if i["source"] == "data servers")
        assert servers["state"] == "ok", servers
