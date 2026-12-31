"""A prompt saved from the roles page replaces the repo prompt for new meetings."""

import shutil
from dataclasses import replace
from pathlib import Path

from meeting.prompts import LOCAL_PROMPTS, prompt_file, role_system_prompt
from tests.meeting.harness import REPO_ROOT, fake_llm, meeting_harness


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(REPO_ROOT / "prompts", root / "prompts")
    shutil.copytree(REPO_ROOT / "skills", root / "skills")
    return root


def test_prompt_file_prefers_the_local_copy(tmp_path: Path) -> None:
    root = _root(tmp_path)
    assert (
        prompt_file(root, "trader", "prompts/trader.md") == root / "prompts/trader.md"
    )
    local = root / LOCAL_PROMPTS / "trader.md"
    local.parent.mkdir(parents=True)
    local.write_text("mine", encoding="utf-8")
    assert prompt_file(root, "trader", "prompts/trader.md") == local
    assert prompt_file(root, "nobody", None) is None


async def test_meeting_uses_the_local_prompt(tmp_path: Path) -> None:
    root = _root(tmp_path)
    local = root / LOCAL_PROMPTS / "trader.md"
    local.parent.mkdir(parents=True)
    local.write_text("LOCAL TRADER PROMPT", encoding="utf-8")
    async with meeting_harness(tmp_path) as h:
        ctx = replace(h.context("m-1", "premarket", fake_llm()), project_root=root)
        assert (await role_system_prompt(ctx, "trader")).startswith(
            "LOCAL TRADER PROMPT"
        )


async def test_running_meeting_keeps_its_cached_prompt(tmp_path: Path) -> None:
    root = _root(tmp_path)
    async with meeting_harness(tmp_path) as h:
        ctx = replace(h.context("m-1", "premarket", fake_llm()), project_root=root)
        before = await role_system_prompt(ctx, "trader")
        local = root / LOCAL_PROMPTS / "trader.md"
        local.parent.mkdir(parents=True)
        local.write_text("CHANGED MID MEETING", encoding="utf-8")
        assert await role_system_prompt(ctx, "trader") == before
        fresh = replace(ctx, prompt_cache={})
        assert (await role_system_prompt(fresh, "trader")).startswith(
            "CHANGED MID MEETING"
        )


async def test_a_role_that_has_not_spoken_keeps_the_meeting_start_prompt(
    tmp_path: Path,
) -> None:
    from meeting.prompts import list_review_prompt, warm_prompts

    root = _root(tmp_path)
    async with meeting_harness(tmp_path) as h:
        ctx = replace(h.context("m-1", "premarket", fake_llm()), project_root=root)
        await warm_prompts(ctx)
        local = root / LOCAL_PROMPTS
        local.mkdir(parents=True)
        (local / "portfolio_manager.md").write_text("EDITED", encoding="utf-8")
        (local / "list_review.md").write_text("EDITED", encoding="utf-8")
        assert not (await role_system_prompt(ctx, "portfolio_manager")).startswith(
            "EDITED"
        )
        assert not (await list_review_prompt(ctx)).startswith("EDITED")
