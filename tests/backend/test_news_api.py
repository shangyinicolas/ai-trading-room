"""The news endpoints and how the config page treats the monitor's settings."""

from datetime import timedelta
from pathlib import Path

from newswatch.models import (
    Alert,
    AlertAction,
    Category,
    Direction,
    Scope,
    Urgency,
    Verdict,
)
from newswatch.sources.base import SourceHealth
from newswatch.store import NewsStore
from tests.backend.harness import running_backend
from tests.newswatch.helpers import NOW, make_item


class FakeWatch:
    def health(self) -> list[SourceHealth]:
        ok = SourceHealth(name="alpaca")
        ok.ok(NOW)
        return [ok, SourceHealth(name="sec_edgar", enabled=False, note="needs contact")]


async def test_requires_login(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend, backend.client() as client:
        for path in (
            "/api/news",
            "/api/news/alerts",
            "/api/news/sources",
            "/api/news/briefing",
        ):
            assert (await client.get(path)).status_code == 401


async def test_monitor_off_answers_disabled_and_empty(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        news = (await client.get("/api/news")).json()
        alerts = (await client.get("/api/news/alerts")).json()
        sources = (await client.get("/api/news/sources")).json()
        await client.aclose()
    assert news == {"enabled": False, "items": []}
    assert alerts == {"enabled": False, "alerts": [], "items": {}}
    assert sources == {"enabled": False, "sources": []}


async def _seed(store: NewsStore) -> None:
    macro = make_item(
        "Fed holds rates",
        item_id="fed:1",
        source="fed",
        category=Category.MACRO,
        symbols=(),
        official=True,
        published_at=NOW - timedelta(hours=2),
    )
    stock = make_item("Acme recall", item_id="alpaca:2", published_at=NOW)
    hidden = make_item("Zeta noise", item_id="alpaca:3", symbols=("ZETA",))
    await store.add_item(macro, passed_filter=True, filter_reason="official")
    await store.add_item(stock, passed_filter=True, filter_reason="held")
    await store.add_item(hidden, passed_filter=False, filter_reason="no watch")
    await store.set_verdict(
        "alpaca:2",
        Verdict(
            score=9,
            scope=Scope.SYMBOL,
            direction=Direction.BEARISH,
            urgency=Urgency.NOW,
            reason="Recall.",
            triaged_at=NOW,
        ),
    )
    await store.add_alert(
        Alert(item_id="alpaca:2", score=9, action=AlertAction.NOTIFIED, note="", at=NOW)
    )


async def test_items_alerts_and_sources_with_filters(tmp_path: Path) -> None:
    store = await NewsStore.open(tmp_path / "meetings.db")
    try:
        async with running_backend(tmp_path) as backend:
            backend.services.news_store = store
            backend.services.newswatch = FakeWatch()  # pyright: ignore[reportAttributeAccessIssue]
            await _seed(store)
            client = await backend.logged_in()
            everything = (await client.get("/api/news")).json()
            scored = (await client.get("/api/news", params={"min_score": 9})).json()
            macro = (await client.get("/api/news", params={"category": "macro"})).json()
            since = (NOW - timedelta(minutes=1)).isoformat()
            recent = (await client.get("/api/news", params={"since": since})).json()
            raw = (
                await client.get("/api/news", params={"include_filtered": "true"})
            ).json()
            alerts = (await client.get("/api/news/alerts")).json()
            sources = (await client.get("/api/news/sources")).json()
            bad = await client.get("/api/news", params={"min_score": 11})
            await client.aclose()
    finally:
        await store.close()
    assert everything["enabled"] is True
    assert {i["item"]["item_id"] for i in everything["items"]} == {"fed:1", "alpaca:2"}
    assert [i["item"]["item_id"] for i in scored["items"]] == ["alpaca:2"]
    assert scored["items"][0]["verdict"]["score"] == 9
    assert [i["item"]["item_id"] for i in macro["items"]] == ["fed:1"]
    assert [i["item"]["item_id"] for i in recent["items"]] == ["alpaca:2"]
    assert len(raw["items"]) == 3
    assert alerts["alerts"][0]["item_id"] == "alpaca:2"
    assert alerts["items"]["alpaca:2"]["item"]["headline"] == "Acme recall"
    assert [s["name"] for s in sources["sources"]] == ["alpaca", "sec_edgar"]
    assert sources["sources"][0]["state"] == "ok"
    assert sources["sources"][1]["state"] == "off"
    assert bad.status_code == 422


async def test_config_page_never_shows_the_contact(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        local = backend.config_dir / "local" / "newswatch.yaml"
        local.write_text(
            'enabled: true\ncontact: "someone at example.test"\n', encoding="utf-8"
        )
        client = await backend.logged_in()
        response = await client.get("/api/config")
        await client.aclose()
    overview = response.json()
    assert "someone at example.test" not in response.text
    (group,) = [g for g in overview["groups"] if g["name"] == "newswatch"]
    assert group["editable"] is True
    assert group["configured"] is True
    assert "contact" not in group["values"]
    assert {"ALPACA_KEY_ID", "ALPACA_SECRET"} <= {
        s["name"] for s in overview["secrets"]
    }


async def test_briefing_lists_waiting_and_shown_items(tmp_path: Path) -> None:
    store = await NewsStore.open(tmp_path / "meetings.db")
    try:
        async with running_backend(tmp_path) as backend:
            backend.services.news_store = store
            now = backend.services.lists.clock.now()
            waiting = make_item("Acme recall", item_id="alpaca:1", fetched_at=now)
            shown = make_item("Zeta merger", item_id="alpaca:2", fetched_at=now)
            stale = make_item("Old news", item_id="alpaca:3", fetched_at=now)
            for item in (waiting, shown, stale):
                await store.add_item(item, passed_filter=True, filter_reason="t")
            verdict = Verdict(
                score=6,
                scope=Scope.SYMBOL,
                direction=Direction.BEARISH,
                urgency=Urgency.TODAY,
                reason="Recall.",
                triaged_at=now,
            )
            await store.add_briefing("alpaca:1", verdict, "below_threshold", now)
            await store.add_briefing("alpaca:2", verdict, "blocked_cap", now)
            await store.add_briefing(
                "alpaca:3", verdict, "not_urgent", now - timedelta(hours=30)
            )
            await store.consume_briefing(
                "m-9", now, since=now - timedelta(hours=1), limit=0, also="alpaca:2"
            )
            client = await backend.logged_in()
            body = (await client.get("/api/news/briefing")).json()
            await client.aclose()
    finally:
        await store.close()
    assert body["enabled"] is True
    queued = {e["item"]["item_id"]: e for e in body["waiting"]}
    assert set(queued) == {"alpaca:1"}
    shown_ids = {e["item"]["item_id"]: e for e in body["consumed"]}
    assert "alpaca:2" in shown_ids
    assert shown_ids["alpaca:2"]["consumed_by_meeting_id"] == "m-9"
    assert shown_ids["alpaca:2"]["reason_queued"] == "blocked_cap"
    assert "alpaca:3" not in queued  # past the 18 hour window


async def test_briefing_is_off_without_the_monitor(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        body = (await client.get("/api/news/briefing")).json()
        await client.aclose()
    assert body == {"enabled": False, "waiting": [], "consumed": []}
