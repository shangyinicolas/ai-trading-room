"""Saving a config keeps its comments, order and untouched values."""

from pathlib import Path

import pytest
import yaml

from backend.config_admin.yaml_io import (
    read_values,
    redact,
    render_update,
    write_atomic,
)


def test_render_update_keeps_comments_and_untouched_values() -> None:
    src = "# top\nmax_positions: 5  # how many\nquote_max_age_s: 30\n"
    out = render_update(src, {"max_positions": 4, "quote_max_age_s": 30})
    assert "# top" in out
    assert "# how many" in out
    assert "max_positions: 4" in out
    assert "quote_max_age_s: 30" in out


def test_render_update_writes_decimals_as_quoted_strings() -> None:
    out = render_update(
        'stock_max_weight_pct: "0.20"\n', {"stock_max_weight_pct": "0.15"}
    )
    assert out == 'stock_max_weight_pct: "0.15"\n'


def test_render_update_replaces_lists_whole() -> None:
    src = "stages:\n  - {kind: manager_open, roles: [manager]}\n"
    out = render_update(src, {"stages": [{"kind": "trader", "roles": ["trader"]}]})
    assert yaml.safe_load(out) == {"stages": [{"kind": "trader", "roles": ["trader"]}]}


def test_render_update_drops_keys_missing_from_values() -> None:
    out = render_update("a: 1\nb: 2\n", {"a": 1})
    assert yaml.safe_load(out) == {"a": 1}


def test_read_values_falls_back_to_the_example(tmp_path: Path) -> None:
    (tmp_path / "local").mkdir()
    (tmp_path / "risk.example.yaml").write_text("max_positions: 5\n", encoding="utf-8")
    assert read_values(tmp_path, "risk") == ({"max_positions": 5}, False)
    (tmp_path / "local" / "risk.yaml").write_text(
        "max_positions: 3\n", encoding="utf-8"
    )
    assert read_values(tmp_path, "risk") == ({"max_positions": 3}, True)


def test_write_atomic_replaces_and_leaves_no_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "local" / "risk.yaml"
    write_atomic(target, "a: 1\n")
    write_atomic(target, "a: 2\n")
    assert target.read_text(encoding="utf-8") == "a: 2\n"
    assert [p.name for p in target.parent.iterdir()] == ["risk.yaml"]


def test_redact_drops_a_dotted_path() -> None:
    values = {"moomoo": {"acc_id": 1, "host": "h"}, "adapter": "moomoo"}
    assert redact(values, ("moomoo.acc_id",)) == {
        "moomoo": {"host": "h"},
        "adapter": "moomoo",
    }


def test_redact_ignores_a_missing_section() -> None:
    assert redact({"moomoo": None}, ("moomoo.acc_id",)) == {"moomoo": None}


def test_untouched_strings_keep_their_quoting() -> None:
    src = 'display_name: Trader\nopen_at: "09:30"\n'
    out = render_update(src, {"display_name": "Trader", "open_at": "09:30"})
    assert out == src


def test_a_changed_quoted_string_stays_quoted() -> None:
    out = render_update('open_at: "09:30"\n', {"open_at": "09:45"})
    assert out == 'open_at: "09:45"\n'


def test_editing_one_list_item_keeps_comments_on_the_others() -> None:
    src = (
        "roles:\n"
        "  # the first\n"
        "  - id: a\n"
        "    model: m1\n"
        "  # the second\n"
        "  - id: b\n"
        "    model: m1\n"
    )
    out = render_update(
        src, {"roles": [{"id": "a", "model": "m1"}, {"id": "b", "model": "m2"}]}
    )
    assert "# the first" in out
    assert "# the second" in out
    assert yaml.safe_load(out)["roles"][1]["model"] == "m2"


def test_new_stage_items_follow_the_list_flow_style() -> None:
    src = "stages:\n  - {kind: a, roles: [x]}\n"
    out = render_update(
        src, {"stages": [{"kind": "a", "roles": ["x"]}, {"kind": "b", "roles": ["y"]}]}
    )
    assert out == "stages:\n  - {kind: a, roles: [x]}\n  - {kind: b, roles: [y]}\n"


def test_saving_unchanged_example_files_changes_nothing() -> None:
    config = Path(__file__).resolve().parents[2] / "config"
    for name in ("risk", "scheduler", "meeting", "roles", "guard"):
        src = (config / f"{name}.example.yaml").read_text(encoding="utf-8")
        assert render_update(src, yaml.safe_load(src)) == src, name


def test_a_new_time_value_is_quoted_so_it_stays_a_time() -> None:
    out = render_update("enabled: false\n", {"enabled": False, "close_at": "15:45"})
    assert yaml.safe_load(out)["close_at"] == "15:45"


def test_write_atomic_flushes_the_file_to_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from backend.config_admin import yaml_io

    synced: list[int] = []
    real = os.fsync

    def recording(fd: int) -> None:
        synced.append(fd)
        real(fd)

    monkeypatch.setattr(yaml_io.os, "fsync", recording)
    target = tmp_path / "risk.yaml"
    yaml_io.write_atomic(target, "a: 1\n")
    assert target.read_text(encoding="utf-8") == "a: 1\n"
    assert synced


def test_get_path_tells_missing_from_none() -> None:
    from backend.config_admin.yaml_io import MISSING, get_path

    data = {"a": {"b": None, "c": 1}}
    assert get_path(data, "a.c") == 1
    assert get_path(data, "a.b") is None
    assert get_path(data, "a.x") is MISSING
    assert get_path(data, "z.x") is MISSING


def test_with_hidden_fills_only_what_the_page_did_not_send() -> None:
    from backend.config_admin.yaml_io import with_hidden

    current = {"moomoo": {"port": 1, "acc_id": 7}, "contact": "me"}
    sent = {"moomoo": {"port": 2}}
    out = with_hidden(current, sent, ("moomoo.acc_id", "contact"))
    assert out == {"moomoo": {"port": 2, "acc_id": 7}, "contact": "me"}
    assert sent == {"moomoo": {"port": 2}}  # the input is not changed
    # A value that was sent stays as sent (the save refuses it as a locked field).
    forged = with_hidden(current, {"contact": "other"}, ("contact",))
    assert forged == {"contact": "other"}
    # No parent section: nothing is invented.
    assert with_hidden(current, {}, ("moomoo.acc_id",)) == {}


def test_render_update_with_hidden_values_is_byte_for_byte() -> None:
    from backend.config_admin.yaml_io import with_hidden

    src = "# a\nport: 1  # keep me\nacc_id: 123456789\n"
    merged = with_hidden(yaml.safe_load(src), {"port": 2}, ("acc_id",))
    out = render_update(src, merged)
    assert out == src.replace("port: 1", "port: 2")


def test_redact_text_drops_hidden_paths_and_keeps_comments() -> None:
    from backend.config_admin.yaml_io import redact_text

    src = "# top\nmoomoo:\n  port: 1  # port\n  acc_id: 123456789\ncontact: me\n"
    out = redact_text(src, ("moomoo.acc_id", "contact"))
    assert "123456789" not in out
    assert "contact" not in out
    assert "# top" in out
    assert "# port" in out
    assert "port: 1" in out
    assert redact_text(src, ()) == src
