"""Active lessons are appended to a role's system prompt, once per meeting."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from meeting.prompts import read_role_prompt, role_system_prompt, warm_prompts
from reflection.rules import LessonPlan
from tests.meeting.harness import REPO_ROOT, fake_llm, meeting_harness

AT = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)
SECTION = (
    "## Lessons from past reviews\n"
    "These come from earlier reviews of your work; they are experience, not new "
    "rules.\n"
    "1. Check a second source.\n"
    "2. Size down before earnings."
)


async def test_role_prompt_ends_with_lessons(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = replace(
            h.context("m-1", "premarket", fake_llm()),
            lessons={
                "trader": ("Check a second source.", "Size down before earnings.")
            },
        )
        prompt = await role_system_prompt(ctx, "trader")
        assert prompt.endswith("\n\n" + SECTION)
        assert "You cannot place orders" in prompt


async def test_no_lessons_no_section(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())
        assert "Lessons from past reviews" not in await role_system_prompt(
            ctx, "trader"
        )
    roles = h.roles
    assert "Lessons" not in read_role_prompt(REPO_ROOT, roles, "trader")


async def test_lessons_loaded_once_per_meeting(tmp_path: Path) -> None:
    async with meeting_harness(tmp_path) as h:
        store = h.store
        first = await store.start_reflection("manual", AT)
        assert first is not None
        await store.finish_reflection(
            first,
            status="done",
            at=AT,
            plan=LessonPlan(add=[("trader", "Check a second source.")]),
        )
        ctx = h.context("m-1", "premarket", fake_llm())
        await warm_prompts(ctx)
        assert ctx.lessons == {"trader": ("Check a second source.",)}
        second = await store.start_reflection("manual", AT)
        assert second is not None
        await store.finish_reflection(
            second,
            status="done",
            at=AT,
            plan=LessonPlan(add=[("trader", "Later lesson.")]),
        )
        prompt = await role_system_prompt(ctx, "trader")
        assert "Check a second source." in prompt
        assert "Later lesson." not in prompt


async def test_symbol_lessons_loaded_once_and_kept_out_of_role_prompts(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        store = h.store
        first = await store.start_reflection("manual", AT)
        assert first is not None
        await store.finish_reflection(
            first,
            status="done",
            at=AT,
            plan=LessonPlan(
                add=[("trader", "Role lesson.")],
                symbol_add=[("NVDA", "Stock lesson.")],
            ),
        )
        ctx = h.context("m-1", "premarket", fake_llm())
        await warm_prompts(ctx)
        assert ctx.symbol_lessons == {"NVDA": ("Stock lesson.",)}
        assert ctx.lessons == {"trader": ("Role lesson.",)}
        prompt = await role_system_prompt(ctx, "trader")
        assert "Role lesson." in prompt
        assert "Stock lesson." not in prompt
        second = await store.start_reflection("manual", AT)
        assert second is not None
        await store.finish_reflection(
            second,
            status="done",
            at=AT,
            plan=LessonPlan(symbol_add=[("NVDA", "Later stock lesson.")]),
        )
        assert ctx.symbol_lessons == {"NVDA": ("Stock lesson.",)}


async def test_briefing_lists_only_that_symbols_lessons(tmp_path: Path) -> None:
    from meeting.stages import briefing

    async with meeting_harness(tmp_path) as h:
        ctx = h.context("m-1", "premarket", fake_llm())
        ctx.lessons = {"trader": ("Role lesson.",)}
        ctx.symbol_lessons = {
            "AAA": ("Wait for the print.", "Fade gaps."),
            "BBB": ("Other stock.",),
        }
        text = await briefing(ctx, "AAA")
        quiet = await briefing(ctx, "ZZZ")
    assert (
        "Lessons on AAA from past reviews:\n1. Wait for the print.\n2. Fade gaps."
        in text
    )
    assert "Other stock." not in text
    assert "Role lesson." not in text
    assert "Lessons on" not in quiet


async def test_role_lessons_written_before_the_symbol_column_still_load(
    tmp_path: Path,
) -> None:
    async with meeting_harness(tmp_path) as h:
        await h.store._db.execute(  # pyright: ignore[reportPrivateUsage]
            "INSERT INTO lessons (role_id, text, status, created_at, confirmed_at) "
            "VALUES ('trader', 'Old lesson.', 'active', ?, ?)",
            (AT.isoformat(), AT.isoformat()),
        )
        await h.store._db.commit()  # pyright: ignore[reportPrivateUsage]
        ctx = h.context("m-1", "premarket", fake_llm())
        await warm_prompts(ctx)
        assert ctx.lessons == {"trader": ("Old lesson.",)}
        assert ctx.symbol_lessons == {}
        assert "Old lesson." in await role_system_prompt(ctx, "trader")
