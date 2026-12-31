from datetime import UTC, datetime
from pathlib import Path

from meeting.store import MeetingStore
from universe.consideration import ListAction, current_list

AT = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


async def test_list_round_trip(tmp_path: Path) -> None:
    store = await MeetingStore.open(tmp_path / "m.db")
    try:
        assert not await store.has_list()
        batch = await store.seed_list([("SPY", "index"), ("XLE", "energy")], AT)
        change = await store.add_list_change(
            "XOM", ListAction.ADD, "strong", "meeting:m1", AT
        )
        assert await store.has_list()
    finally:
        await store.close()
    reopened = await MeetingStore.open(tmp_path / "m.db")
    try:
        changes = await reopened.list_changes()
    finally:
        await reopened.close()
    assert [e.symbol for e in current_list(changes)] == ["SPY", "XLE", "XOM"]
    assert {c.batch_id for c in changes[:2]} == {batch}
    assert changes[-1] == change
    assert change.created_at == AT
