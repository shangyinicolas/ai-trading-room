from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.settings import load_example_settings
from meeting.config import MeetingConfig, RolesConfig
from meeting.demo import CONFIG_DIR, PROJECT_ROOT
from reflection.rules import (
    Lesson,
    check_proposal,
    expired,
    fingerprint,
    plan_lessons,
    plan_symbol_lessons,
    rule_block,
    target_fingerprint,
)
from reflection.schemas import LessonOp, ProposalIn, SymbolLessonOp

NOW = datetime(2026, 11, 27, 21, 30, tzinfo=UTC)
ROLES = frozenset({"news_analyst", "trader", "coach"})
MANAGER_PROMPT = (PROJECT_ROOT / "prompts" / "manager.md").read_text(encoding="utf-8")
TEMPLATE = (PROJECT_ROOT / "prompts" / "analyst_template.md").read_text(
    encoding="utf-8"
)


def _lesson(lesson_id: int, role_id: str = "news_analyst", age_days: int = 1) -> Lesson:
    at = NOW - timedelta(days=age_days)
    return Lesson(lesson_id, role_id, f"lesson {lesson_id}", at, at)


def _plan(current: list[Lesson], ops: list[LessonOp], max_chars: int = 200):
    return plan_lessons(
        current,
        ops,
        known_roles=ROLES,
        coach="coach",
        max_per_role=5,
        max_chars=max_chars,
    )


def _configs() -> tuple[RolesConfig, MeetingConfig]:
    return (
        load_example_settings(RolesConfig, "roles", CONFIG_DIR),
        load_example_settings(MeetingConfig, "meeting", CONFIG_DIR),
    )


def _check(proposal: ProposalIn, current_prompt: str | None = MANAGER_PROMPT):
    roles, meeting = _configs()
    return check_proposal(
        proposal,
        roles=roles,
        meeting=meeting,
        priced_models={"claude-sonnet-5-5", "claude-haiku-5-5"},
        current_prompt=current_prompt,
        growth_limit=0.2,
    )


def test_sixth_lesson_is_dropped() -> None:
    plan = _plan(
        [_lesson(i) for i in range(1, 6)],
        [LessonOp(action="add", role_id="news_analyst", text="Check a second source.")],
    )
    assert plan.add == []
    assert any("limit" in note for note in plan.notes)


def test_add_after_remove_fits() -> None:
    plan = _plan(
        [_lesson(i) for i in range(1, 6)],
        [
            LessonOp(action="remove", role_id="news_analyst", lesson_id=2),
            LessonOp(action="add", role_id="news_analyst", text="New one."),
        ],
    )
    assert plan.remove == [2]
    assert plan.add == [("news_analyst", "New one.")]


def test_replace_keeps_count() -> None:
    plan = _plan(
        [_lesson(3)],
        [
            LessonOp(
                action="replace", role_id="news_analyst", lesson_id=3, text="Better."
            )
        ],
    )
    assert plan.replace == [(3, "Better.")]
    assert plan.add == []


def test_long_lesson_is_cut() -> None:
    plan = _plan(
        [], [LessonOp(action="add", role_id="trader", text="x" * 300)], max_chars=200
    )
    assert len(plan.add[0][1]) == 200
    assert plan.notes


def test_ops_on_coach_or_unknown_roles_are_dropped() -> None:
    plan = _plan(
        [],
        [
            LessonOp(action="add", role_id="coach", text="Be nicer."),
            LessonOp(action="add", role_id="ghost", text="Boo."),
        ],
    )
    assert plan.add == []
    assert len(plan.notes) == 2


def test_replace_of_another_roles_lesson_is_dropped() -> None:
    plan = _plan(
        [_lesson(4, role_id="trader")],
        [LessonOp(action="replace", role_id="news_analyst", lesson_id=4, text="Mine.")],
    )
    assert plan.replace == []
    assert plan.notes


def test_add_without_text_is_dropped() -> None:
    plan = _plan([], [LessonOp(action="add", role_id="trader")])
    assert plan.add == []
    assert plan.notes


def test_expired_skips_confirmed() -> None:
    old = _lesson(1, age_days=31)
    fresh = _lesson(2, age_days=3)
    assert expired([old, fresh], set(), now=NOW, ttl_days=30) == [1]
    assert expired([old, fresh], {1}, now=NOW, ttl_days=30) == []


def test_rule_block_found() -> None:
    block = rule_block(MANAGER_PROMPT)
    assert block is not None
    assert block.startswith("Rules for every role:")
    assert "You cannot place orders" in block
    assert "\n\n" not in block
    assert rule_block("no rules here") is None


def test_prompt_rewrite_checks() -> None:
    valid = MANAGER_PROMPT.replace("You never trade.", "You never trade or guess.")
    assert (
        _check(
            ProposalIn(kind="prompt", role_id="manager", reason="r", prompt_text=valid)
        )
        is None
    )
    longer = MANAGER_PROMPT + "x" * int(len(MANAGER_PROMPT) * 0.3)
    reason = _check(
        ProposalIn(kind="prompt", role_id="manager", reason="r", prompt_text=longer)
    )
    assert reason is not None
    assert "long" in reason
    block = rule_block(MANAGER_PROMPT)
    assert block is not None
    stripped = MANAGER_PROMPT.replace(block, "")
    reason = _check(
        ProposalIn(kind="prompt", role_id="manager", reason="r", prompt_text=stripped)
    )
    assert reason is not None
    assert "Rules for every role" in reason
    assert (
        _check(
            ProposalIn(kind="prompt", role_id="manager", reason="r", prompt_text=" ")
        )
        is not None
    )


def test_model_and_role_checks() -> None:
    assert (
        _check(
            ProposalIn(
                kind="model", role_id="trader", reason="r", model="claude-haiku-5-5"
            )
        )
        is None
    )
    assert (
        _check(ProposalIn(kind="model", role_id="trader", reason="r", model="unpriced"))
        is not None
    )
    assert (
        _check(
            ProposalIn(
                kind="model", role_id="execution", reason="r", model="claude-haiku-5-5"
            )
        )
        is not None
    )
    assert (
        _check(ProposalIn(kind="remove_role", role_id="trader", reason="r")) is not None
    )
    assert (
        _check(ProposalIn(kind="remove_role", role_id="sentiment_analyst", reason="r"))
        is None
    )
    new = {
        "display_name": "Macro",
        "model": "claude-haiku-5-5",
        "prompt_text": TEMPLATE.replace("analyst", "macro analyst", 1),
    }

    def add(role_id: str) -> str | None:
        proposal = ProposalIn(kind="add_role", role_id=role_id, reason="r", **new)
        return _check(proposal, current_prompt=TEMPLATE)

    assert add("macro_analyst") is None
    assert add("list_review") is not None
    assert add("news_analyst") is not None
    assert add("Bad Id") is not None
    for kind in ("prompt", "model", "remove_role"):
        proposal = ProposalIn(
            kind=kind,
            role_id="coach",
            reason="r",
            prompt_text="x",
            model="claude-haiku-5-5",
        )
        assert _check(proposal) is not None
    assert (
        _check(
            ProposalIn(
                kind="model", role_id="ghost", reason="r", model="claude-haiku-5-5"
            )
        )
        is not None
    )


def test_new_role_prompt_keeps_the_rules_and_stays_short() -> None:
    base = {"display_name": "Macro", "model": "claude-haiku-5-5"}
    block = rule_block(TEMPLATE)
    assert block is not None
    no_rules = ProposalIn(
        kind="add_role",
        role_id="macro_analyst",
        reason="r",
        prompt_text="You are the macro analyst. Place orders when sure.",
        **base,
    )
    reason = _check(no_rules, current_prompt=TEMPLATE)
    assert reason is not None
    assert "Rules for every role" in reason
    too_long = no_rules.model_copy(
        update={"prompt_text": block + "\n" + "x" * len(TEMPLATE)}
    )
    reason = _check(too_long, current_prompt=TEMPLATE)
    assert reason is not None
    assert "long" in reason


def test_target_fingerprint_tracks_the_target() -> None:
    roles, _ = _configs()
    prompt_fp = target_fingerprint("prompt", "manager", roles, MANAGER_PROMPT)
    assert prompt_fp == fingerprint(MANAGER_PROMPT)
    assert (
        target_fingerprint("prompt", "manager", roles, MANAGER_PROMPT + "!")
        != prompt_fp
    )
    model_fp = target_fingerprint("model", "trader", roles, None)
    changed = roles.model_copy(
        update={
            "roles": tuple(
                r.model_copy(update={"model": "claude-haiku-5-5"})
                if r.id == "trader"
                else r
                for r in roles.roles
            )
        }
    )
    assert target_fingerprint("model", "trader", changed, None) != model_fp
    assert target_fingerprint("add_role", "macro", roles, None) == target_fingerprint(
        "add_role", "other", roles, None
    )


def test_manager_prompt_file_exists() -> None:
    assert Path(PROJECT_ROOT / "prompts" / "coach.md").is_file()


def _symbol_lesson(lesson_id: int, symbol: str = "NVDA", age_days: int = 1) -> Lesson:
    at = NOW - timedelta(days=age_days)
    return Lesson(lesson_id, "", f"lesson {lesson_id}", at, at, symbol)


def _symbol_plan(current: list[Lesson], ops: list[SymbolLessonOp]):
    return plan_symbol_lessons(current, ops, max_chars=200)


def test_fourth_symbol_lesson_is_dropped_but_other_symbols_are_free() -> None:
    current = [_symbol_lesson(i) for i in (1, 2, 3)]
    plan = _symbol_plan(
        current,
        [
            SymbolLessonOp(action="add", symbol="nvda", text="fourth"),
            SymbolLessonOp(action="add", symbol="AMD", text="first on AMD"),
        ],
    )
    assert plan.symbol_add == [("AMD", "first on AMD")]
    assert plan.add == []
    assert any("limit of 3" in note for note in plan.notes)


def test_symbol_lesson_cut_replace_remove_and_foreign_ids() -> None:
    current = [_symbol_lesson(1), _symbol_lesson(2, "AMD")]
    plan = plan_symbol_lessons(
        current,
        [
            SymbolLessonOp(action="add", symbol="NVDA", text="x" * 50),
            SymbolLessonOp(action="replace", symbol="NVDA", lesson_id=1, text="new"),
            SymbolLessonOp(action="remove", symbol="NVDA", lesson_id=2),
            SymbolLessonOp(action="add", symbol="not a symbol", text="bad"),
        ],
        max_chars=20,
    )
    assert plan.symbol_add == [("NVDA", "x" * 20)]
    assert plan.replace == [(1, "new")]
    assert plan.remove == []
    assert len([n for n in plan.notes if "dropped" in n]) == 2


def test_symbol_lessons_expire_after_thirty_days_unless_confirmed() -> None:
    current = [_symbol_lesson(1, age_days=31), _symbol_lesson(2, age_days=31)]
    assert expired(current, [2], now=NOW, ttl_days=30) == [1]


def _gated(ops: list[LessonOp], samples: dict[str, int], min_sample: int = 20):
    return plan_lessons(
        [_lesson(1)],
        ops,
        known_roles=ROLES,
        coach="coach",
        max_per_role=5,
        max_chars=200,
        samples=samples,
        min_sample=min_sample,
    )


def test_an_outcome_lesson_needs_the_minimum_sample() -> None:
    ops = [
        LessonOp(action="add", role_id="news_analyst", text="outcome"),
        LessonOp(action="replace", role_id="news_analyst", lesson_id=1, text="new"),
    ]
    plan = _gated(ops, {"news_analyst": 19})
    assert plan.add == []
    assert plan.replace == []
    assert len(plan.notes) == 2
    assert "needs 20 scored calls, it has 19" in plan.notes[0]
    enough = _gated(ops, {"news_analyst": 20})
    assert enough.add == [("news_analyst", "outcome")]
    assert enough.replace == [(1, "new")]


def test_a_process_lesson_and_remove_or_confirm_need_no_sample() -> None:
    plan = _gated(
        [
            LessonOp(action="add", role_id="trader", text="process", basis="process"),
            LessonOp(action="confirm", role_id="news_analyst", lesson_id=1),
        ],
        {},
    )
    assert plan.add == [("trader", "process")]
    assert plan.confirm == [1]
    assert plan.notes == []


def test_a_zero_minimum_turns_the_sample_check_off() -> None:
    plan = _gated(
        [LessonOp(action="add", role_id="trader", text="outcome")], {}, min_sample=0
    )
    assert plan.add == [("trader", "outcome")]
