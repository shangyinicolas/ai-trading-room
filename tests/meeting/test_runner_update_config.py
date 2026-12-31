"""New meetings use configs saved on the settings page; running ones keep theirs."""

from pathlib import Path

from tests.meeting.harness import fake_llm, meeting_harness
from tests.meeting.test_runner import runner_for


async def test_new_meetings_use_the_new_config(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        first = await runner.start("premarket", ["NVDA"], trigger="manual")
        kinds = {
            name: kind.model_copy(update={"debate_rounds": 3})
            for name, kind in h.meetings.meetings.items()
        }
        new_meetings = h.meetings.model_copy(update={"meetings": kinds})
        new_risk = h.risk.model_copy(update={"max_positions": 2})
        runner.update_config(roles=h.roles, meetings=new_meetings, risk=new_risk)
        second = await runner.start("premarket", ["NVDA"], trigger="manual")
        await runner.wait(first)
        await runner.wait(second)
        old_ctx = runner._contexts[first]  # pyright: ignore[reportPrivateUsage]
        new_ctx = runner._contexts[second]  # pyright: ignore[reportPrivateUsage]
        await runner.close()
    assert (
        old_ctx.kind_config.debate_rounds
        == h.meetings.meetings["premarket"].debate_rounds
    )
    assert new_ctx.kind_config.debate_rounds == 3
    assert old_ctx.risk.max_positions == h.risk.max_positions
    assert new_ctx.risk.max_positions == 2


async def test_meeting_contexts_load_their_prompts_at_the_start(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        runner = runner_for(h, fake_llm())
        meeting = await runner.start("premarket", ["NVDA"], trigger="manual")
        await runner.wait(meeting)
        ctx = runner._contexts[meeting]  # pyright: ignore[reportPrivateUsage]
        await runner.close()
    assert "portfolio_manager" in ctx.prompt_cache
    assert "manager" in ctx.prompt_cache
