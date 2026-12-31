"""Invariants that must be able to fail."""

from decimal import Decimal
from pathlib import Path

import pytest

from core.settings import RiskSettings
from sim.checks import (
    LedgerFill,
    duplicate_decisions,
    ledger_violations,
    still_open,
)
from sim.runner import SimConfig, load_config, simulate
from tests.sim.test_runner import HISTORY, UNIVERSE

D = Decimal


def test_ledger_matches_fills() -> None:
    fills = [
        LedgerFill("buy", "AAA", D(2), D(100)),
        LedgerFill("buy", "BBB", D(1), D(50)),
        LedgerFill("sell", "AAA", D(1), D(110)),
    ]
    assert ledger_violations(D(1000), fills, D(860), {"AAA": D(1), "BBB": D(1)}) == []


def test_ledger_catches_a_lost_fill_and_wrong_cash() -> None:
    fills = [LedgerFill("buy", "AAA", D(2), D(100))]
    problems = ledger_violations(D(1000), fills, D(900), {"AAA": D(1)})
    assert any("cash" in p for p in problems)
    assert any("AAA" in p for p in problems)


def test_ledger_catches_a_holding_without_fills() -> None:
    assert ledger_violations(D(1000), [], D(1000), {"ZZZ": D(3)}) != []


def test_duplicate_decisions_are_found() -> None:
    orders = [
        ("m-1:AAA", "filled"),
        ("m-1:AAA", "filled"),
        ("m-1:BBB", "rejected"),
        ("m-1:BBB", "filled"),
    ]
    assert duplicate_decisions(orders) == ["m-1:AAA"]


def test_uncertain_counts_as_still_open() -> None:
    assert still_open("uncertain")
    assert still_open("submitted")
    assert not still_open("cancelled")


async def test_meeting_running_when_the_clock_moves_is_a_violation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from sim import rule_llm, runner

    real_speak = rule_llm.RuleLlm.speak

    async def slow_speak(self: rule_llm.RuleLlm, request: object) -> object:
        await asyncio.sleep(0.2)
        return await real_speak(self, request)  # type: ignore[arg-type]

    async def no_wait(*args: object) -> None:
        return None

    monkeypatch.setattr(rule_llm.RuleLlm, "speak", slow_speak)
    monkeypatch.setattr(runner, "_wait_meetings", no_wait)
    report = await simulate(HISTORY, SimConfig(days=1), tmp_path, universe=UNIVERSE)
    assert any("still running when the clock moved" in v for v in report.violations)


async def test_outage_requires_lost_then_restored(tmp_path: Path) -> None:
    report = await simulate(
        HISTORY, SimConfig(days=3, gateway_outage_on_day=2), tmp_path, universe=UNIVERSE
    )
    assert report.violations == []
    assert "connection-lost" in report.days[1].notice_kinds
    assert "connection-restored" in report.days[2].notice_kinds


def test_load_config_prefers_local(tmp_path: Path) -> None:
    example = Path("config/risk.example.yaml").read_text(encoding="utf-8")
    (tmp_path / "local").mkdir()
    (tmp_path / "risk.example.yaml").write_text(example, encoding="utf-8")
    assert load_config(RiskSettings, "risk", tmp_path)[1] == "example"
    local = example.replace(
        'limit_price_max_deviation_pct: "0.01"', 'limit_price_max_deviation_pct: "0.02"'
    )
    (tmp_path / "local" / "risk.yaml").write_text(local, encoding="utf-8")
    settings, source = load_config(RiskSettings, "risk", tmp_path)
    assert source == "local"
    assert settings.limit_price_max_deviation_pct == D("0.02")
