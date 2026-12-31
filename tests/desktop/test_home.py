import json
import os
import socket
from pathlib import Path

import pytest

from backend.settings import BackendSettings
from core.settings import BrokerSettings, load_settings
from desktop import home as app_home
from desktop.home import (
    APP_DIR_ENV,
    Choice,
    Ports,
    configure,
    free_ports,
    home_of,
    load_choice,
    prepare,
    read_env,
    save_choice,
    write_env,
)
from guard.settings import GuardSettings
from mcp_servers.data.settings import DataSettings

PORTS = Ports(9001, 9002, 9003)


@pytest.fixture(autouse=True)
def app_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(APP_DIR_ENV, str(tmp_path))
    return tmp_path


def test_first_run_makes_a_complete_home_with_fresh_secrets() -> None:
    home = home_of("demo")
    prepare(home)
    env = read_env(home)
    for name in (
        "AI_TRADER_WEB_PASSWORD",
        "AI_TRADER_SESSION_SECRET",
        "BROKER_TRADING_TOKEN",
    ):
        assert len(env[name]) >= 32
    assert (home / "prompts" / "manager.md").is_file()
    assert (home / "config" / "local" / "risk.yaml").is_file()
    prepare(home_of("moomoo"))
    other = read_env(home_of("moomoo"))
    assert other["BROKER_TRADING_TOKEN"] != env["BROKER_TRADING_TOKEN"]


def test_an_update_keeps_the_owners_settings_and_keys() -> None:
    home = home_of("demo")
    prepare(home)
    write_env(home, {"OPENAI_API_KEY": "sk-mine"})
    risk = home / "config" / "local" / "risk.yaml"
    risk.write_text("mine: 1\n", encoding="utf-8")
    before = read_env(home)
    prepare(home)
    assert read_env(home) == before
    assert before["OPENAI_API_KEY"] == "sk-mine"
    assert risk.read_text(encoding="utf-8") == "mine: 1\n"


def test_keys_that_would_break_the_file_are_refused() -> None:
    home = home_of("demo")
    prepare(home)
    before = (home / ".env").read_bytes()
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        write_env(home, {"OPENAI_API_KEY": "x\nBROKER_TRADING_TOKEN=y"})
    assert (home / ".env").read_bytes() == before


@pytest.mark.skipif(os.name == "nt", reason="file modes are a Unix matter")
def test_only_the_owner_can_read_the_keys() -> None:
    home = home_of("demo")
    prepare(home)
    assert (home / ".env").stat().st_mode & 0o077 == 0


def test_the_choice_reaches_every_service() -> None:
    home = home_of("moomoo")
    prepare(home)
    configure(home, Choice("moomoo", "real"), PORTS)
    config = home / "config"
    backend = load_settings(BackendSettings, "backend", config)
    broker = load_settings(BrokerSettings, "broker", config)
    guard = load_settings(GuardSettings, "guard", config)
    data = load_settings(DataSettings, "data", config)
    assert (backend.port, backend.llm) == (9001, "real")
    assert (broker.readonly_port, broker.trading_port) == (9002, 9003)
    assert broker.adapter == "moomoo"
    assert broker.moomoo is not None
    assert broker.moomoo.trd_env == "SIMULATE"
    assert data.moomoo_enabled
    for settings in (backend, guard, data):
        assert settings.broker_readonly_url == "http://127.0.0.1:9002/mcp"
    for settings in (backend, guard):
        assert settings.broker_trading_url == "http://127.0.0.1:9003/mcp"


def test_a_hand_edited_moomoo_section_is_left_alone() -> None:
    home = home_of("moomoo")
    prepare(home)
    configure(home, Choice("moomoo"), PORTS)
    path = home / "config" / "local" / "broker.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("port: 11111", "port: 11112"), encoding="utf-8")
    configure(home, Choice("moomoo"), Ports(1, 2, 3))
    assert "port: 11112" in path.read_text(encoding="utf-8")


def test_the_demo_never_asks_moomoo() -> None:
    home = home_of("demo")
    prepare(home)
    configure(home, Choice(), PORTS)
    config = home / "config"
    assert load_settings(BrokerSettings, "broker", config).adapter == "fake"
    assert not load_settings(DataSettings, "data", config).moomoo_enabled


def test_a_damaged_choice_means_setup_again(app_folder: Path) -> None:
    assert load_choice() is None
    save_choice(Choice("moomoo", "real"))
    assert load_choice() == Choice("moomoo", "real")
    (app_folder / "app.json").write_text(
        json.dumps({"broker": "other", "models": "real"}), encoding="utf-8"
    )
    assert load_choice() is None


def test_a_taken_port_is_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        busy = taken.getsockname()[1]
        monkeypatch.setattr(app_home, "_PORTS", (busy, 0, 0))
        ports = free_ports()
    assert busy not in (ports.web, ports.readonly, ports.trading)
    assert len({ports.web, ports.readonly, ports.trading}) == 3
