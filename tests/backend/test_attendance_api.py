"""Attendance over the web API: core, bench, pins and reviews."""

from pathlib import Path

from tests.backend.harness import running_backend


async def test_overview_shape(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        store = backend.meeting.store
        await store.save_attendance_review(
            "m-1",
            "premarket",
            {"summary": "s", "next_invites": ["news_analyst"], "reason": "earnings"},
            backend.meeting.clock.now(),
        )
        client = await backend.logged_in()
        response = await client.get("/api/attendance")
        await client.aclose()
    assert response.status_code == 200
    body = response.json()
    assert body["core"][0] == "manager"
    assert body["max_analyst_invites"] == 3
    assert set(body["deletable"]) == {
        "fundamentals_analyst",
        "news_analyst",
        "sentiment_analyst",
    }
    kinds = {k["kind"]: k for k in body["kinds"]}
    assert set(kinds) == {"premarket", "lite", "news"}
    bench = {b["id"]: b for b in kinds["premarket"]["bench"]}
    assert bench["news_analyst"]["stage"] == "analysts"
    assert bench["news_analyst"]["group"] is False
    assert bench["bull_researcher"]["group"] is True
    assert bench["news_analyst"]["description"]
    assert "technical_analyst" not in bench
    assert kinds["premarket"]["review"]["next_invites"] == ["news_analyst"]
    assert kinds["premarket"]["review"]["reason"] == "earnings"
    assert len(kinds["premarket"]["history"]) == 1
    assert kinds["lite"]["review"] is None
    assert kinds["lite"]["pins"] == []


async def test_pins_complete_debate_groups(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        response = await client.put(
            "/api/attendance/premarket/pins",
            json={"roles": ["bull_researcher", "news_analyst"]},
        )
        stored = await backend.meeting.store.attendance_pins("premarket")
        await client.aclose()
    assert response.status_code == 200
    assert set(response.json()["pins"]) == {
        "news_analyst",
        "bull_researcher",
        "bear_researcher",
    }
    assert set(stored) == {"news_analyst", "bull_researcher", "bear_researcher"}


async def test_pins_refuse_roles_off_the_bench(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        core = await client.put(
            "/api/attendance/premarket/pins", json={"roles": ["trader"]}
        )
        missing = await client.put("/api/attendance/nope/pins", json={"roles": []})
        await client.aclose()
    assert core.status_code == 422
    assert missing.status_code == 404


async def test_needs_a_session(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = backend.client()
        response = await client.get("/api/attendance")
        await client.aclose()
    assert response.status_code == 401
