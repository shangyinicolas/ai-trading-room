"""The absence lines: one per failure kind, fixed advice, nothing raw."""

from notify.render import AbsenceLine, render_absence_lines


def _a(role: str, code: str, attempts: int = 1) -> AbsenceLine:
    return AbsenceLine(role, code, attempts)


def test_nobody_absent_gives_nothing() -> None:
    assert render_absence_lines([]) == []


def test_lines_merge_by_kind_and_advice_follows() -> None:
    lines = render_absence_lines(
        [
            _a("news_analyst", "timeout", 2),
            _a("trader", "timeout", 2),
            _a("pm", "quota"),
        ],
    )
    assert lines == [
        "news_analyst, trader: timed out (failed after 2 tries)",
        "pm: ran out of balance",
        "If it keeps timing out, check the network or the timeout.",
        "Top up at the provider's console.",
    ]


def test_an_unknown_or_missing_code_reads_as_unknown() -> None:
    assert render_absence_lines([_a("trader", "something_new")])[0] == (
        "trader: failed for an unknown reason"
    )


def test_the_note_is_made_only_of_fixed_words_and_role_ids() -> None:
    lines = render_absence_lines([_a("trader", "auth")])
    assert lines == [
        "trader: key rejected or missing",
        "Check the provider's key in .env.",
    ]


def test_every_reason_has_words_and_advice() -> None:
    from meeting.recovery import Reason

    for reason in Reason:
        lines = render_absence_lines([_a("r", reason.value)])
        assert len(lines) == 2
        assert all(line and "{" not in line for line in lines)
