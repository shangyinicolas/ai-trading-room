"""Prompts edited on the roles page: saved locally, versioned, restorable."""

import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from backend.config_admin.prompts import (
    prompt_keys,
    read_prompt,
    restore_default,
    save_prompt,
)
from core.settings import load_example_settings
from meeting.config import RolesConfig
from meeting.prompts import LOCAL_PROMPTS
from meeting.store import MeetingStore

REPO = Path(__file__).resolve().parents[2]
AT = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
ROLES = load_example_settings(RolesConfig, "roles", REPO / "config")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    shutil.copytree(REPO / "prompts", root / "prompts")
    return root


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


def test_prompt_keys_are_llm_roles_and_list_review() -> None:
    keys = prompt_keys(ROLES)
    assert "trader" in keys
    assert "list_review" in keys
    assert "execution" not in keys


def test_read_default_prompt(root: Path) -> None:
    out = read_prompt(root, ROLES, "trader")
    assert out.key == "trader"
    assert out.is_custom is False
    assert out.text == (root / "prompts/trader.md").read_text(encoding="utf-8")


async def test_save_then_restore_default(root: Path, store: MeetingStore) -> None:
    default = (root / "prompts/trader.md").read_text(encoding="utf-8")
    saved = await save_prompt(root, store, ROLES, "trader", "mine", AT)
    assert saved.is_custom is True
    assert (root / LOCAL_PROMPTS / "trader.md").read_text(encoding="utf-8") == "mine"
    restored = await restore_default(root, store, ROLES, "trader", AT)
    assert restored.is_custom is False
    assert restored.text == default
    assert not (root / LOCAL_PROMPTS / "trader.md").exists()
    versions = await store.config_versions("prompt:trader")
    assert [v.before_text for v in versions] == ["mine", None]
    assert [v.after_text for v in versions] == [default, "mine"]


async def test_list_review_prompt_is_editable(root: Path, store: MeetingStore) -> None:
    saved = await save_prompt(root, store, ROLES, "list_review", "lr", AT)
    assert saved.text == "lr"
    assert (root / LOCAL_PROMPTS / "list_review.md").is_file()


async def test_unknown_or_code_role_key_is_refused(
    root: Path, store: MeetingStore
) -> None:
    with pytest.raises(KeyError):
        read_prompt(root, ROLES, "execution")
    with pytest.raises(KeyError):
        await save_prompt(root, store, ROLES, "ghost", "x", AT)
