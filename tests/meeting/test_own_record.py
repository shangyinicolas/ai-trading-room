"""An analyst's own last calls on a symbol, read from the latest snapshot."""

import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from meeting.own_record import GUIDANCE, own_record_line
from tests.meeting.harness import Harness, fake_llm, meeting_harness
from tests.meeting.test_runner import runner_for

AT = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
DAY = date(2026, 11, 2)


def outcome(
    n: int,
    label: str = "bullish",
    signal: float = 1.0,
    relative: list[float | None] | None = None,
    status: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "meeting_id": f"m{n}",
        "made_at": (AT - timedelta(days=n)).isoformat(),
        "entry_day": (DAY - timedelta(days=n)).isoformat(),
        "label": label,
        "signal": signal,
        "returns": [None, None],
        "relative": relative if relative is not None else [0.004, -0.012],
        "status": status if status is not None else ["scored", "scored"],
    }


def snapshot(outcomes: list[dict[str, Any]], symbol: str = "NVDA") -> dict[str, Any]:
    return {
        "computed_at": AT.isoformat(),
        "price_source": "test",
        "horizons": [1, 5],
        "min_sample": 5,
        "skipped_symbols": [],
        "roles": [
            {
                "role_id": "news_analyst",
                "kind": "analyst",
                "calls": len(outcomes),
                "horizons": [],
                "symbols": [
                    {
                        "symbol": symbol,
                        "calls": len(outcomes),
                        "horizons": [],
                        "outcomes": outcomes,
                    }
                ],
            }
        ],
    }


async def line(
    tmp_path: Path, content: dict[str, Any] | None, enabled: bool = True
) -> str:
    async with meeting_harness(tmp_path) as h:
        if content is not None:
            await h.store.save_track_record(AT, content)
        ctx = _context(h, enabled)
        return await own_record_line(ctx, "news_analyst", "NVDA")


def _context(h: Harness, enabled: bool = True):
    kind = h.meetings.meetings["premarket"].model_copy(
        update={"track_record_in_briefing": enabled}
    )
    return h.context("m", "premarket", fake_llm(), kind_config=kind)


async def test_three_newest_calls_newest_first_with_verdicts(tmp_path: Path) -> None:
    calls = [
        outcome(1, "bullish", 1.0, [0.004, -0.012]),
        outcome(2, "bearish", -1.0, [0.02, -0.03]),
        outcome(3, "neutral", 0.0, [0.01, 0.0]),
        outcome(4, "bullish", 1.0),
    ]
    text = await line(tmp_path, snapshot([calls[2], calls[0], calls[3], calls[1]]))
    rows = text.splitlines()
    assert rows[0] == (
        "Your own last calls on NVDA (from the track record computed 2026-11-18 "
        "07:00 New York time, open-to-open move against SPY):"
    )
    assert rows[1:4] == [
        "- 2026-11-01: bullish; 1 day +0.4% vs SPY right; 5 days -1.2% vs SPY wrong",
        "- 2026-10-31: bearish; 1 day +2.0% vs SPY wrong; 5 days -3.0% vs SPY right",
        "- 2026-10-30: neutral; 1 day +1.0% vs SPY; 5 days +0.0% vs SPY",
    ]
    assert rows[4] == GUIDANCE
    assert len(rows) == 5


async def test_pending_and_missing_wording(tmp_path: Path) -> None:
    calls = [outcome(1, relative=[None, None], status=["pending", "missing"])]
    text = await line(tmp_path, snapshot(calls))
    assert "1 day not matured; 5 days no price data" in text


async def test_old_snapshot_without_status_is_not_matured(tmp_path: Path) -> None:
    call = outcome(1)
    call.pop("status")
    text = await line(tmp_path, snapshot([call]))
    assert "1 day not matured; 5 days not matured" in text


async def test_moves_follow_the_horizons_not_fixed_positions(tmp_path: Path) -> None:
    content = snapshot(
        [outcome(1, relative=[-0.05, 0.004, 0.0], status=["scored"] * 3)]
    )
    content["horizons"] = [3, 1, 5]
    text = await line(tmp_path, content)
    assert "1 day +0.4% vs SPY right; 5 days +0.0% vs SPY" in text


async def test_label_note_when_view_and_signal_disagree(tmp_path: Path) -> None:
    calls = [
        outcome(1, "neutral", 0.5, [0.01, 0.01]),
        outcome(2, "neutral", -0.5, [0.01, 0.01]),
        outcome(3, "bearish", 0.0, [0.01, 0.01]),
        outcome(4, "bullish", 0.0, [0.01, 0.01]),
    ]
    text = await line(tmp_path, snapshot(calls))
    rows = text.splitlines()
    assert rows[1].startswith("- 2026-11-01: neutral (claims leaned bullish); ")
    assert "1 day +1.0% vs SPY right" in rows[1]
    assert rows[2].startswith("- 2026-10-31: neutral (claims leaned bearish); ")
    assert "1 day +1.0% vs SPY wrong" in rows[2]
    assert rows[3].startswith("- 2026-10-30: bearish (claims balanced it out); ")
    assert "1 day +1.0% vs SPY;" in rows[3]
    text = await line(tmp_path / "b", snapshot([calls[3]]))
    assert "bullish (claims balanced it out)" in text


async def test_agreeing_labels_have_no_note(tmp_path: Path) -> None:
    calls = [
        outcome(1, "bullish", 0.5),
        outcome(2, "bearish", -0.5),
        outcome(3, "neutral", 0.0),
    ]
    text = await line(tmp_path, snapshot(calls))
    assert "(claims" not in text


async def test_header_time_is_new_york_time(tmp_path: Path) -> None:
    content = snapshot([outcome(1)])
    content["computed_at"] = datetime(2026, 11, 19, 1, 0, tzinfo=UTC).isoformat()
    text = await line(tmp_path, content)
    assert "computed 2026-11-18 20:00 New York time" in text


async def test_spy_has_no_line(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_track_record(AT, snapshot([outcome(1)], symbol="SPY"))
        assert await own_record_line(_context(h), "news_analyst", "SPY") == ""


async def test_flag_off_returns_empty(tmp_path: Path) -> None:
    assert await line(tmp_path, snapshot([outcome(1)]), enabled=False) == ""


async def test_no_snapshot_returns_empty(tmp_path: Path) -> None:
    assert await line(tmp_path, None) == ""


async def test_corrupt_snapshot_returns_empty_and_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert await line(tmp_path, {"roles": "nope"}) == ""
    assert "unreadable" in caplog.text


async def test_role_without_calls_on_the_symbol_returns_empty(tmp_path: Path) -> None:
    assert await line(tmp_path, snapshot([outcome(1)], symbol="AMD")) == ""
    async with meeting_harness(tmp_path / "other") as h:
        await h.store.save_track_record(AT, snapshot([outcome(1)]))
        assert await own_record_line(_context(h), "technical_analyst", "NVDA") == ""


async def test_snapshot_is_read_once_per_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_track_record(AT, snapshot([outcome(1)]))
        reads = 0
        original = h.store.latest_track_record

        async def counted():
            nonlocal reads
            reads += 1
            return await original()

        h.store.latest_track_record = counted  # type: ignore[method-assign]
        ctx = _context(h)
        await own_record_line(ctx, "news_analyst", "NVDA")
        await own_record_line(ctx, "news_analyst", "AMD")
    assert reads == 1


async def test_only_the_analyst_with_a_record_is_briefed(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store.save_track_record(AT, snapshot([outcome(1)]))
        llm = fake_llm()
        runner = runner_for(h, llm)
        meeting_id = await runner.start("premarket", ["NVDA"], trigger="manual")
        await runner.wait(meeting_id)
        await runner.close()

    def blocks(role: str) -> list[str]:
        return [m for c in llm.calls if c.role_id == role for m in c.messages]

    marker = "Your own last calls on NVDA"
    news = blocks("news_analyst")
    assert any(m.startswith(marker) for m in news)
    index = next(i for i, m in enumerate(news) if m.startswith(marker))
    assert news[index + 1].startswith("Current time")
    assert news[index + 2] == "Write your report."
    for role in ("technical_analyst", "trader"):
        assert not any(marker in m for m in blocks(role))


async def test_a_failing_store_read_gives_no_line_and_is_not_retried(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        reads = 0

        async def broken():
            nonlocal reads
            reads += 1
            raise OSError("disk gone")

        h.store.latest_track_record = broken  # type: ignore[method-assign]
        ctx = _context(h)
        assert await own_record_line(ctx, "news_analyst", "NVDA") == ""
        assert await own_record_line(ctx, "news_analyst", "AMD") == ""
    assert reads == 1
