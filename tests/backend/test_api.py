from pathlib import Path

from tests.backend.harness import Backend, running_backend


async def _run_meeting(backend: Backend, symbols: list[str]) -> str:
    client = await backend.logged_in()
    response = await client.post(
        "/api/meetings", json={"kind": "premarket", "symbols": symbols}
    )
    await client.aclose()
    assert response.status_code == 200, response.text
    meeting_id: str = response.json()["meeting_id"]
    await backend.runner.wait(meeting_id)
    return meeting_id


async def test_every_api_route_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        statuses = [
            (await client.get(path)).status_code
            for path in [
                "/api/meetings",
                "/api/meetings/x",
                "/api/meetings/x/events",
                "/api/roles",
                "/api/summary",
            ]
        ]
        statuses.append(
            (
                await client.post(
                    "/api/meetings", json={"kind": "premarket", "symbols": ["NVDA"]}
                )
            ).status_code
        )
        statuses.append(
            (await client.post("/api/ask", json={"question": "x"})).status_code
        )
    assert set(statuses) == {401}


async def test_replay_matches_stored_events(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        meeting_id = await _run_meeting(backend, ["NVDA"])
        client = await backend.logged_in()
        replay = (await client.get(f"/api/meetings/{meeting_id}/events")).json()
        later = (
            await client.get(f"/api/meetings/{meeting_id}/events?after_seq=10")
        ).json()
        stored = await backend.meeting.store.events(meeting_id)
        await client.aclose()
    assert replay == [e.model_dump(mode="json") for e in stored]
    assert [e["seq"] for e in later] == [e.seq for e in stored if e.seq > 10]


async def test_meeting_list_and_detail(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        meeting_id = await _run_meeting(backend, ["NVDA", "SPY"])
        client = await backend.logged_in()
        listed = (await client.get("/api/meetings")).json()
        detail = (await client.get(f"/api/meetings/{meeting_id}")).json()
        missing = await client.get("/api/meetings/nope")
        missing_events = await client.get("/api/meetings/nope/events")
        await client.aclose()
    assert [m["meeting_id"] for m in listed] == [meeting_id]
    assert detail["symbols"] == ["NVDA", "SPY"]
    assert detail["status"] == "finished"
    assert float(detail["llm_cost_usd"]) > 0
    assert missing.status_code == 404
    assert missing_events.status_code == 404


async def test_roles_lists_roles_and_meeting_participants(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/roles")).json()
        await client.aclose()
    roles = {role["id"]: role for role in body["roles"]}
    assert roles["portfolio_manager"]["skills"] == ["market-breadth-reading"]
    assert roles["execution"]["kind"] == "code"
    assert "sentiment_analyst" in body["meetings"]["premarket"]
    assert "sentiment_analyst" not in body["meetings"]["lite"]


async def test_summary_shows_account_and_llm_cost(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        await _run_meeting(backend, ["NVDA"])
        client = await backend.logged_in()
        body = (await client.get("/api/summary")).json()
        await client.aclose()
    assert body["cash_usd"] == "10000"
    assert body["equity_usd"] == "10000"
    assert float(body["llm_cost_usd"]) > 0
    assert float(body["llm_cost_aud"]) > float(body["llm_cost_usd"])


async def test_manual_meetings_can_be_turned_off(tmp_path: Path) -> None:
    async with running_backend(tmp_path, allow_manual_meetings=False) as backend:
        client = await backend.logged_in()
        response = await client.post(
            "/api/meetings", json={"kind": "premarket", "symbols": ["NVDA"]}
        )
        await client.aclose()
    assert response.status_code == 403


async def test_start_meeting_rejects_bad_input(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        unknown_kind = await client.post(
            "/api/meetings", json={"kind": "weekly", "symbols": ["NVDA"]}
        )
        bad_symbol = await client.post(
            "/api/meetings", json={"kind": "premarket", "symbols": ["NV DA"]}
        )
        await client.aclose()
    assert unknown_kind.status_code == 400
    assert bad_symbol.status_code == 422


async def test_ask_manager(tmp_path: Path) -> None:
    from tests.meeting.harness import fake_llm

    async with running_backend(
        tmp_path, llm=fake_llm(manager=["All cash."])
    ) as backend:
        client = await backend.logged_in()
        body = (await client.post("/api/ask", json={"question": "holdings?"})).json()
        await client.aclose()
    assert body == {"answer": "All cash."}
