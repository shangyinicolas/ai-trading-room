"""Fault drills: a restart mid-meeting and a gateway outage for the guard."""

from pathlib import Path

from sim.runner import SimConfig, simulate
from tests.sim.test_runner import HISTORY, UNIVERSE


async def test_restart_mid_meeting_resumes_without_duplicates(tmp_path: Path) -> None:
    report = await simulate(
        HISTORY, SimConfig(days=2, restart_on_day=1), tmp_path, universe=UNIVERSE
    )
    assert report.violations == []
    first = report.days[0]
    assert [m.status for m in first.meetings] == ["finished"]
    meeting_id = first.meetings[0].meeting_id
    # The meeting was still running when the runner stopped, and was resumed.
    assert f"runner restarted; resumed {meeting_id}" in first.notes
    decisions = [(o.symbol, o.side) for o in first.orders if o.source == "execution"]
    assert len(decisions) == len(set(decisions))  # nothing sent twice


async def test_gateway_outage_day(tmp_path: Path) -> None:
    report = await simulate(
        HISTORY,
        SimConfig(days=3, gateway_outage_on_day=2),
        tmp_path,
        universe=UNIVERSE,
    )
    assert report.violations == []
    assert any("gateway" in n.lower() for n in report.notices)
    assert len(report.days) == 3
