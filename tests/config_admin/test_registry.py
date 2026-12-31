"""The registry lists every config file with how a change takes effect."""

from pathlib import Path

from backend.config_admin.registry import GROUPS, example_path, local_path

CONFIG = Path(__file__).resolve().parents[2] / "config"


def test_groups_cover_every_config_file() -> None:
    names = {
        p.name.removesuffix(".example.yaml") for p in CONFIG.glob("*.example.yaml")
    }
    assert set(GROUPS) == names


def test_every_group_is_editable_and_says_how_it_applies() -> None:
    assert all(g.editable for g in GROUPS.values())
    assert GROUPS["risk"].applies == ("next_meeting", "restart_broker")
    assert GROUPS["scheduler"].applies == ("next_tick",)
    assert GROUPS["meeting"].applies == ("next_meeting",)
    assert GROUPS["roles"].applies == ("next_meeting",)
    assert GROUPS["guard"].applies == ("restart_guard",)
    assert GROUPS["universe"].applies == ("next_meeting", "restart_broker")
    assert GROUPS["pricing"].applies == ("next_meeting",)
    assert GROUPS["newswatch"].applies == ("immediate",)
    assert GROUPS["newswatch"].key_applies == {"enabled": "restart_backend"}
    assert GROUPS["backend"].applies == ("restart_backend",)
    assert GROUPS["broker"].applies == ("restart_broker",)
    assert GROUPS["data"].applies == ("restart_backend",)


def test_secrets_are_hidden_and_locked() -> None:
    assert "moomoo.acc_id" in GROUPS["broker"].hidden
    assert "contact" in GROUPS["newswatch"].hidden
    for group in GROUPS.values():
        assert set(group.hidden) <= set(group.locked_paths)


def test_real_money_fields_are_locked_with_a_reason() -> None:
    locked = {f.path: f for f in GROUPS["broker"].locked}
    for path in ("adapter", "moomoo.trd_env", "virtual_capital_usd", "stop_file"):
        assert locked[path].text
    assert locked["moomoo.trd_env"].reason == "real_money"
    assert {f.path for f in GROUPS["backend"].locked} >= {"host", "data_dir"}


def test_every_locked_path_names_a_real_field() -> None:
    from backend.config_admin.reference import walk

    for group in GROUPS.values():
        paths = {row.path.replace(".*.", ".") for row in walk(group)}
        for locked in group.locked:
            assert locked.path in paths, (group.name, locked.path)
            assert locked.reason
            assert locked.text


def test_key_applies_name_real_fields() -> None:
    from backend.config_admin.reference import walk

    for group in GROUPS.values():
        paths = {row.path for row in walk(group)}
        assert set(group.key_applies) <= paths


def test_example_files_validate_against_their_models() -> None:
    import yaml

    for name, group in GROUPS.items():
        data = yaml.safe_load(example_path(CONFIG, name).read_text(encoding="utf-8"))
        group.model.model_validate(data)


def test_paths(tmp_path: Path) -> None:
    assert local_path(tmp_path, "risk") == tmp_path / "local" / "risk.yaml"
    assert example_path(tmp_path, "risk") == tmp_path / "risk.example.yaml"


def test_notify_is_a_registered_immediate_group() -> None:
    from backend.config_admin.reference import all_rows
    from notify.settings import NotifySettings

    assert GROUPS["notify"].applies == ("immediate",)
    assert GROUPS["notify"].model is NotifySettings
    rows = {r.path: r for r in all_rows() if r.group == "notify"}
    assert set(rows) == {
        "telegram",
        "telegram.role_line_chars",
        "telegram.inbound",
        "telegram.inbound.enabled",
        "telegram.inbound.window_hours",
        "telegram.inbound.reply_timeout_s",
        "telegram.inbound.max_per_hour",
        "telegram.inbound.poll_timeout_s",
    }
    assert rows["telegram.role_line_chars"].info.description
    assert NotifySettings().telegram.role_line_chars == 140
