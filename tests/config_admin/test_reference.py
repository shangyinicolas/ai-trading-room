"""A setting cannot be added without a description and a place in
docs/config-reference.md; locks and loosening rules name real fields."""

from backend.config_admin.checks import RULES
from backend.config_admin.reference import (
    REFERENCE_PATH,
    all_rows,
    generate,
    walk,
)
from backend.config_admin.registry import GROUPS


def test_every_setting_has_a_description() -> None:
    missing = [f"{r.group}.{r.path}" for r in all_rows() if not r.info.description]
    assert missing == [], "add a docstring under each of these fields"


def test_the_reference_document_is_up_to_date() -> None:
    committed = REFERENCE_PATH.read_text(encoding="utf-8")
    assert committed == generate(), (
        "run `uv run python -m scripts.gen_config_reference`"
    )


def test_the_reference_has_no_markdown_table_and_no_dash() -> None:
    text = generate()
    assert "|---" not in text
    assert chr(0x2014) not in text
    assert chr(0x2013) not in text


def test_every_loosening_rule_names_a_real_field() -> None:
    for name, rules in RULES.items():
        paths = {row.path for row in walk(GROUPS[name])}
        for pattern in rules:
            assert any(_matches(pattern, path) for path in paths), (
                f"{name}.{pattern} is not a field"
            )


def _matches(pattern: str, path: str) -> bool:
    a, b = pattern.split("."), path.split(".")
    return len(a) == len(b) and all(x in ("*", y) for x, y in zip(a, b, strict=True))


def test_the_reference_lists_every_locked_field() -> None:
    text = generate()
    for group in GROUPS.values():
        for locked in group.locked:
            assert f"### {group.name}.{locked.path} [" in text
