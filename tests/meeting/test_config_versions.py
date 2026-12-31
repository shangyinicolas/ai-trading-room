"""Every config or prompt save leaves a version that can be restored."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from meeting.store import MeetingStore

AT = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)


@pytest.fixture
async def store(tmp_path: Path) -> AsyncIterator[MeetingStore]:
    opened = await MeetingStore.open(tmp_path / "meetings.db")
    yield opened
    await opened.close()


async def test_versions_list_newest_first(store: MeetingStore) -> None:
    first = await store.record_config_version("risk", "a: 1\n", "a: 2\n", ["a"], AT)
    second = await store.record_config_version(
        "risk", "a: 2\n", "a: 3\n", ["a"], AT + timedelta(minutes=1)
    )
    await store.record_config_version("guard", None, "b: 1\n", ["b"], AT)
    versions = await store.config_versions("risk")
    assert [v.version_id for v in versions] == [second, first]
    assert versions[0].before_text == "a: 2\n"
    assert versions[0].after_text == "a: 3\n"
    assert versions[0].changes == ["a"]
    assert versions[0].saved_at == AT + timedelta(minutes=1)


async def test_fetch_one_version_by_id(store: MeetingStore) -> None:
    version_id = await store.record_config_version("prompt:trader", None, "hi", [], AT)
    version = await store.config_version(version_id)
    assert version is not None
    assert version.target == "prompt:trader"
    assert version.before_text is None


async def test_unknown_version_is_none(store: MeetingStore) -> None:
    assert await store.config_version(999) is None


async def test_list_limit(store: MeetingStore) -> None:
    for minute in range(3):
        await store.record_config_version(
            "risk", None, "x", [], AT + timedelta(minutes=minute)
        )
    assert len(await store.config_versions("risk", limit=2)) == 2
