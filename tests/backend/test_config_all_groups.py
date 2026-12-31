"""Every group is editable from the page: saves, refusals, locks, hidden values,
loosening and history. Fictional values only."""

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from tests.backend.harness import Backend, running_backend

ACCOUNT = "987654321"
"""A made-up account id; it must never leave the file."""
CONTACT = "Test Person test@example.org"


def _example(backend: Backend, name: str) -> dict[str, Any]:
    text = (backend.config_dir / f"{name}.example.yaml").read_text("utf-8")
    return yaml.safe_load(text)


def _local(backend: Backend, name: str) -> Path:
    return backend.config_dir / "local" / f"{name}.yaml"


def _current(backend: Backend, name: str) -> dict[str, Any]:
    path = _local(backend, name)
    if not path.is_file():
        return _example(backend, name)
    return yaml.safe_load(path.read_text("utf-8"))


async def _put(
    client: httpx.AsyncClient,
    name: str,
    values: dict[str, Any],
    *,
    confirm: bool = False,
) -> httpx.Response:
    return await client.put(
        f"/api/config/{name}", json={"values": values, "confirm_loosening": confirm}
    )


def _fields(response: httpx.Response) -> list[str]:
    return [item["field"] for item in response.json()["loosenings"]]


# --- universe ---------------------------------------------------------------------


async def test_universe_widening_needs_confirmation_and_narrowing_does_not(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "universe")
        wider = {**values, "stocks": {**values["stocks"], "ZZZZ": {"sector": "XLK"}}}
        refused = await _put(client, "universe", wider)
        no_file = not _local(backend, "universe").exists()
        confirmed = await _put(client, "universe", wider, confirm=True)
        narrower = {k: v for k, v in wider["stocks"].items() if k != "ZZZZ"}
        tighter = await _put(client, "universe", {**wider, "stocks": narrower})
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == ["stocks"]
    assert no_file
    assert confirmed.status_code == 200
    assert confirmed.json()["applies"] == ["next_meeting", "restart_broker"]
    assert tighter.status_code == 200
    assert "ZZZZ" not in _current(backend, "universe")["stocks"]


async def test_an_invalid_universe_is_refused_and_writes_nothing(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "universe")
        values["inverse_etfs"] = {"SH": "NOPE"}
        response = await _put(client, "universe", values)
        await client.aclose()
    assert response.status_code == 422
    assert not _local(backend, "universe").exists()


async def test_universe_history_and_rollback(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "universe")
        await _put(client, "universe", values | {"seed": {"max_stocks": 4}})
        first = _local(backend, "universe").read_text("utf-8")
        await _put(client, "universe", values | {"seed": {"max_stocks": 2}})
        history = (await client.get("/api/config/history/universe")).json()
        restored = await client.post(
            f"/api/config/rollback/{history[0]['version_id']}",
            json={"confirm_loosening": True},
        )
        await client.aclose()
    assert restored.status_code == 200
    assert _local(backend, "universe").read_text("utf-8") == first
    assert history[0]["changes"] == ["seed.max_stocks"]


# --- pricing ----------------------------------------------------------------------


async def test_lowering_a_price_needs_confirmation_and_raising_does_not(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "pricing")
        model = "claude-haiku-5-5"
        cheaper = yaml.safe_load(yaml.safe_dump(values))
        cheaper["models"][model]["input_per_mtok_usd"] = "0.05"
        dearer = yaml.safe_load(yaml.safe_dump(values))
        dearer["models"][model]["input_per_mtok_usd"] = "0.20"
        refused = await _put(client, "pricing", cheaper)
        raised = await _put(client, "pricing", dearer)
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == [f"models.{model}.input_per_mtok_usd"]
    assert raised.status_code == 200
    assert raised.json()["applies"] == ["next_meeting"]
    saved = _current(backend, "pricing")
    assert str(saved["models"][model]["input_per_mtok_usd"]) == "0.20"


async def test_removing_a_model_a_role_uses_is_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        roles = _current(backend, "roles")
        used = next(r["model"] for r in roles["roles"] if r.get("model"))
        values = _example(backend, "pricing")
        values["models"] = {k: v for k, v in values["models"].items() if k != used}
        response = await _put(client, "pricing", values, confirm=True)
        await client.aclose()
    assert response.status_code == 422
    assert "no price" in str(response.json())
    assert not _local(backend, "pricing").exists()


async def test_negative_and_absurd_prices_are_refused(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "pricing")
        values["models"]["claude-haiku-5-5"]["output_per_mtok_usd"] = "-1"
        negative = await _put(client, "pricing", values, confirm=True)
        values["models"]["claude-haiku-5-5"]["output_per_mtok_usd"] = "0.5"
        values["usd_to_aud"] = "1000"
        absurd = await _put(client, "pricing", values, confirm=True)
        await client.aclose()
    assert negative.status_code == 422
    assert absurd.status_code == 422


# --- newswatch --------------------------------------------------------------------


async def test_lowering_the_wake_threshold_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "newswatch")
        waker = values.get("waker", {})
        lower = {**values, "waker": {**waker, "threshold": 7}}
        higher = {**values, "waker": {**waker, "threshold": 9}}
        refused = await _put(client, "newswatch", lower)
        tightened = await _put(client, "newswatch", higher)
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == ["waker.threshold"]
    assert tightened.status_code == 200
    assert tightened.json()["applies"] == ["immediate"]
    assert _current(backend, "newswatch")["waker"]["threshold"] == 9


@pytest.mark.parametrize(
    ("section", "key", "value", "field"),
    [
        ("waker", "max_per_day", 20, "waker.max_per_day"),
        ("waker", "cooldown_minutes", 5, "waker.cooldown_minutes"),
        ("triage", "daily_budget_usd", "5.00", "triage.daily_budget_usd"),
        ("filter", "max_per_hour", 100, "filter.max_per_hour"),
        ("sources", "ustr", {"enabled": True}, "sources.ustr.enabled"),
        ("earnings", "enabled", True, None),
    ],
)
async def test_cost_and_wake_increases_need_confirmation(
    tmp_path: Path, section: str, key: str, value: Any, field: str | None
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        base = _example(backend, "newswatch")
        section_values = {**base.get(section, {})}
        if section == "earnings":  # the example has it on: switch off, then on
            off = {**base, "earnings": {**section_values, "enabled": False}}
            assert (await _put(client, "newswatch", off)).status_code == 200
        section_values[key] = value
        response = await _put(client, "newswatch", {**base, section: section_values})
        await client.aclose()
    assert response.status_code == 409
    assert (
        field is None
        or field in _fields(response)
        or any(item.endswith(field.split(".")[-1]) for item in _fields(response))
    )


async def test_a_tightening_news_save_needs_no_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        base = _example(backend, "newswatch")
        tighter = {
            **base,
            "waker": {**base["waker"], "max_per_day": 2, "cooldown_minutes": 90}
            if "waker" in base
            else {"max_per_day": 2, "cooldown_minutes": 90},
        }
        response = await _put(client, "newswatch", tighter)
        await client.aclose()
    assert response.status_code == 200


async def test_news_cross_field_rules_name_the_field(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        base = _example(backend, "newswatch")
        briefing = await _put(
            client,
            "newswatch",
            {**base, "waker": {"threshold": 4, "briefing_threshold": 6}},
            confirm=True,
        )
        regex = await _put(
            client,
            "newswatch",
            {**base, "earnings": {"result_patterns": ["(unclosed"]}},
            confirm=True,
        )
        unpriced = await _put(
            client,
            "newswatch",
            {**base, "triage": {"model": "no-such-model"}},
            confirm=True,
        )
        await client.aclose()
    assert briefing.status_code == 422
    assert "briefing_threshold" in str(briefing.json())
    assert regex.status_code == 422
    assert unpriced.status_code == 422
    assert unpriced.json()["errors"][0]["field"] == "triage.model"


async def test_the_news_contact_is_never_shown_or_changed_and_survives_saves(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        text = (backend.config_dir / "newswatch.example.yaml").read_text("utf-8")
        text = text.replace(
            '# contact: "your name and address here"', f'contact: "{CONTACT}"'
        )
        _local(backend, "newswatch").write_text(text, encoding="utf-8")
        client = await backend.logged_in()
        overview = (await client.get("/api/config")).json()
        group = next(g for g in overview["groups"] if g["name"] == "newswatch")
        values = group["values"]
        assert "contact" not in values
        values["max_item_age_minutes"] = 90
        saved = await _put(client, "newswatch", values)
        file_text = _local(backend, "newswatch").read_text("utf-8")
        forged = await _put(client, "newswatch", {**values, "contact": "other"})
        history = await backend.services.store.config_versions("newswatch")
        changes = (await client.get("/api/config/history/newswatch")).json()
        await client.aclose()
    assert saved.status_code == 200
    assert CONTACT not in str(overview) + saved.text
    assert f'contact: "{CONTACT}"' in file_text
    assert "max_item_age_minutes: 90" in file_text
    assert forged.status_code == 403
    assert CONTACT not in str(changes)
    assert all(
        CONTACT not in (v.before_text or "") + (v.after_text or "") for v in history
    )
    assert history


# --- broker -----------------------------------------------------------------------


def _moomoo_file(backend: Backend) -> str:
    text = (backend.config_dir / "broker.example.yaml").read_text("utf-8")
    text = text.replace("adapter: fake", "adapter: moomoo")
    text = text.replace("virtual_capital_usd: null", 'virtual_capital_usd: "1000"')
    text += (
        "moomoo:\n"
        "  host: 127.0.0.1\n"
        "  port: 11111\n"
        "  trd_env: SIMULATE\n"
        f"  acc_id: {ACCOUNT}\n"
    )
    return text


async def test_the_broker_account_id_survives_a_save_byte_for_byte(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        original = _moomoo_file(backend)
        _local(backend, "broker").write_text(original, encoding="utf-8")
        client = await backend.logged_in()
        overview = (await client.get("/api/config")).json()
        values = next(g for g in overview["groups"] if g["name"] == "broker")["values"]
        assert "acc_id" not in values["moomoo"]
        values["broker_call_timeout_s"] = 20
        saved = await _put(client, "broker", values)
        after = _local(backend, "broker").read_text("utf-8")
        history = await backend.services.store.config_versions("broker")
        changes = (await client.get("/api/config/history/broker")).json()
        await client.aclose()
    assert saved.status_code == 200, saved.text
    assert f"  acc_id: {ACCOUNT}\n" in after
    assert after == original.replace(
        "broker_call_timeout_s: 10", "broker_call_timeout_s: 20"
    )
    assert ACCOUNT not in overview.__str__() + saved.text + str(changes)
    assert changes[0]["changes"] == ["broker_call_timeout_s"]
    assert history
    assert all(
        ACCOUNT not in (v.before_text or "") + (v.after_text or "") for v in history
    )


async def test_rolling_back_a_broker_save_keeps_the_account_id(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        original = _moomoo_file(backend)
        _local(backend, "broker").write_text(original, encoding="utf-8")
        client = await backend.logged_in()
        values = next(
            g
            for g in (await client.get("/api/config")).json()["groups"]
            if g["name"] == "broker"
        )["values"]
        await _put(client, "broker", {**values, "broker_call_timeout_s": 20})
        version = (await client.get("/api/config/history/broker")).json()[0]
        restored = await client.post(
            f"/api/config/rollback/{version['version_id']}",
            json={"confirm_loosening": True},
        )
        await client.aclose()
    assert restored.status_code == 200
    assert _local(backend, "broker").read_text("utf-8") == original


@pytest.mark.parametrize(
    "change",
    [
        {"stop_file": "elsewhere"},
        {"virtual_capital_usd": "999999"},
        {"readonly_port": 9000},
        {"db_path": "data/other.db"},
        {"moomoo": {"host": "10.0.0.5", "port": 11111, "trd_env": "SIMULATE"}},
        {"moomoo": {"host": "127.0.0.1", "port": 11112, "trd_env": "SIMULATE"}},
    ],
)
async def test_locked_broker_fields_cannot_be_changed_from_the_page(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    async with running_backend(tmp_path) as backend:
        original = _moomoo_file(backend)
        _local(backend, "broker").write_text(original, encoding="utf-8")
        client = await backend.logged_in()
        values = next(
            g
            for g in (await client.get("/api/config")).json()["groups"]
            if g["name"] == "broker"
        )["values"]
        response = await _put(client, "broker", {**values, **change}, confirm=True)
        await client.aclose()
    assert response.status_code == 403
    assert _local(backend, "broker").read_text("utf-8") == original


async def test_real_money_cannot_be_chosen_from_the_page(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        original = _moomoo_file(backend)
        _local(backend, "broker").write_text(original, encoding="utf-8")
        client = await backend.logged_in()
        values = next(
            g
            for g in (await client.get("/api/config")).json()["groups"]
            if g["name"] == "broker"
        )["values"]
        values["moomoo"] = {**values["moomoo"], "trd_env": "REAL"}
        real = await _put(client, "broker", values, confirm=True)
        values["moomoo"] = {**values["moomoo"], "trd_env": "SIMULATE", "acc_id": 1}
        forged = await _put(client, "broker", values, confirm=True)
        values["adapter"] = "fake"
        swapped = await _put(client, "broker", values, confirm=True)
        await client.aclose()
    assert real.status_code in (403, 422)
    assert forged.status_code == 403
    assert swapped.status_code in (403, 422)
    assert _local(backend, "broker").read_text("utf-8") == original


async def test_a_real_account_survives_a_save_of_another_field(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        original = _moomoo_file(backend).replace("trd_env: SIMULATE", "trd_env: REAL")
        _local(backend, "broker").write_text(original, encoding="utf-8")
        client = await backend.logged_in()
        values = next(
            g
            for g in (await client.get("/api/config")).json()["groups"]
            if g["name"] == "broker"
        )["values"]
        values["order_poll_interval_s"] = 9
        saved = await _put(client, "broker", values, confirm=True)
        await client.aclose()
    assert saved.status_code == 200
    text = _local(backend, "broker").read_text("utf-8")
    assert "trd_env: REAL" in text
    assert f"acc_id: {ACCOUNT}" in text
    assert "order_poll_interval_s: 9" in text


async def test_broker_applies_says_restart_the_broker(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "broker")
        response = await _put(client, "broker", {**values, "order_poll_interval_s": 8})
        await client.aclose()
    assert response.status_code == 200
    assert response.json()["applies"] == ["restart_broker"]


# --- backend lock-out protection ---------------------------------------------------


async def test_backend_cannot_lose_its_local_names_or_gain_a_wildcard(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "backend")
        none_left = await _put(
            client, "backend", {**values, "allowed_hosts": ["pc.tail1.ts.net"]}
        )
        empty = await _put(client, "backend", {**values, "allowed_hosts": []})
        wildcard = await _put(
            client, "backend", {**values, "allowed_hosts": ["localhost", "*"]}
        )
        await client.aclose()
    assert none_left.status_code == 422
    assert "keep 127.0.0.1 or localhost" in str(none_left.json())
    assert empty.status_code == 422
    assert wildcard.status_code == 422
    assert not _local(backend, "backend").exists()


async def test_widening_the_allowed_hosts_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "backend")
        wider = {
            **values,
            "allowed_hosts": [*values["allowed_hosts"], "pc.tail1.ts.net"],
        }
        refused = await _put(client, "backend", wider)
        confirmed = await _put(client, "backend", wider, confirm=True)
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == ["allowed_hosts"]
    assert confirmed.status_code == 200
    assert confirmed.json()["applies"] == ["restart_backend"]


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"host": "0.0.0.0"}, 422),
        ({"host": "192.168.1.5"}, 422),
        ({"port": 80}, 422),
        ({"port": 70000}, 422),
        ({"port": 8765}, 422),  # the broker's read-only gateway port
        ({"data_dir": "elsewhere"}, 403),
        ({"broker_trading_url": "http://10.0.0.9:1/mcp"}, 403),
    ],
)
async def test_backend_unsafe_values_are_refused(
    tmp_path: Path, change: dict[str, Any], status: int
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        response = await _put(
            client, "backend", {**_example(backend, "backend"), **change}, confirm=True
        )
        await client.aclose()
    assert response.status_code == status
    assert not _local(backend, "backend").exists()


async def test_changing_the_backend_port_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "backend")
        refused = await _put(client, "backend", {**values, "port": 8100})
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == ["port"]


async def test_turning_on_real_llm_or_manual_meetings_needs_confirmation(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "backend")
        off = await _put(client, "backend", {**values, "allow_manual_meetings": False})
        real = await _put(
            client, "backend", {**values, "allow_manual_meetings": False, "llm": "real"}
        )
        manual = await _put(
            client, "backend", {**values, "allow_manual_meetings": True}
        )
        await client.aclose()
    assert off.status_code == 200
    assert real.status_code == 409
    assert _fields(real) == ["llm"]
    assert manual.status_code == 409


# --- data -------------------------------------------------------------------------


async def test_data_saves_and_its_locked_fields_hold(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "data")
        saved = await _put(client, "data", {**values, "request_timeout_s": 30})
        url = await _put(
            client, "data", {**values, "breadth_detail_url": "https://example.org/x"}
        )
        port = await _put(client, "data", {**values, "moomoo_port": 11112})
        absurd = await _put(client, "data", {**values, "request_timeout_s": 100000})
        await client.aclose()
    assert saved.status_code == 200
    assert saved.json()["applies"] == ["restart_backend"]
    assert url.status_code == 403
    assert port.status_code == 403
    assert absurd.status_code == 422
    assert _current(backend, "data")["request_timeout_s"] == 30


async def test_enabling_a_data_source_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "data")
        off = await _put(client, "data", {**values, "yfinance_enabled": False})
        on = await _put(client, "data", {**values, "yfinance_enabled": True})
        await client.aclose()
    assert off.status_code == 200
    assert on.status_code == 409
    assert _fields(on) == ["yfinance_enabled"]


# --- scheduler additions ----------------------------------------------------------


async def test_enabling_the_scheduler_needs_confirmation(tmp_path: Path) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "scheduler")
        refused = await _put(client, "scheduler", {**values, "enabled": True})
        await client.aclose()
    assert refused.status_code == 409
    assert _fields(refused) == ["enabled"]


# --- shared mechanics --------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["universe", "pricing", "newswatch", "data", "backend"]
)
async def test_a_save_the_backend_cannot_reload_is_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    async with running_backend(tmp_path) as backend:
        assert backend.services.live is not None

        async def broken(_: str) -> None:
            raise RuntimeError("reload broke")

        monkeypatch.setattr(backend.services.live, "reload", broken)
        client = await backend.logged_in()
        values = _example(backend, name)
        if name == "newswatch":
            values["max_item_age_minutes"] = 60
        elif name == "data":
            values["request_timeout_s"] = 33
        elif name == "backend":
            values["allow_manual_meetings"] = False
        elif name == "pricing":
            values["usd_to_aud"] = "1.60"
        else:
            values["seed"] = {"max_stocks": 2}
        response = await _put(client, name, values, confirm=True)
        await client.aclose()
    assert response.status_code == 500
    assert not _local(backend, name).exists()


async def test_loosening_cannot_be_split_across_saves(tmp_path: Path) -> None:
    """Every save is compared with the file as it is now, so two small raises
    each need the confirmation a single big one would."""
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        values = _example(backend, "newswatch")
        base_waker = values.get("waker", {})
        first = await _put(
            client, "newswatch", {**values, "waker": {**base_waker, "max_per_day": 7}}
        )
        confirmed = await _put(
            client,
            "newswatch",
            {**values, "waker": {**base_waker, "max_per_day": 7}},
            confirm=True,
        )
        second = await _put(
            client, "newswatch", {**values, "waker": {**base_waker, "max_per_day": 8}}
        )
        await client.aclose()
    assert first.status_code == 409
    assert confirmed.status_code == 200
    assert second.status_code == 409


async def test_a_corrupt_current_file_makes_every_save_need_confirmation(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        _local(backend, "newswatch").write_text("waker: {threshold: 99}\n", "utf-8")
        client = await backend.logged_in()
        values = _example(backend, "newswatch")
        refused = await _put(client, "newswatch", values)
        confirmed = await _put(client, "newswatch", values, confirm=True)
        await client.aclose()
    assert refused.status_code == 409
    assert confirmed.status_code == 200


def test_the_schema_sent_to_the_page_has_no_input_for_hidden_values() -> None:
    from backend.config_admin.api import _strip_hidden  # pyright: ignore[reportPrivateUsage]
    from backend.config_admin.registry import GROUPS

    for name in ("broker", "newswatch"):
        group = GROUPS[name]
        sent = _strip_hidden(group.model.model_json_schema(), group.hidden)
        text = str(sent)
        assert "acc_id" not in text
        assert "'contact'" not in str(sent.get("properties"))
    # The model itself still has them: only the copy for the page is cut.
    assert "contact" in GROUPS["newswatch"].model.model_json_schema()["properties"]


# --- notify -----------------------------------------------------------------------


async def test_the_push_settings_save_from_the_page_and_reject_bad_values(
    tmp_path: Path,
) -> None:
    async with running_backend(tmp_path) as backend:
        client = await backend.logged_in()
        listing = (await client.get("/api/config")).json()
        saved = await _put(client, "notify", {"telegram": {"role_line_chars": 60}})
        refused = await _put(client, "notify", {"telegram": {"role_line_chars": 5}})
        await client.aclose()
    page = next(g for g in listing["groups"] if g["name"] == "notify")
    assert "telegram" in page["json_schema"]["properties"]
    assert saved.status_code == 200
    assert saved.json()["applies"] == ["immediate"]
    assert refused.status_code == 422
    assert _current(backend, "notify") == {"telegram": {"role_line_chars": 60}}
    assert backend.services.notify_prefs.telegram.role_line_chars == 60
