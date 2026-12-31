import os
import time
from pathlib import Path

import pytest

from core.bind import BIND_HOST_ENV, bind_host
from guard.health import beat, healthy


def test_bind_host_defaults_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(BIND_HOST_ENV, raising=False)
    assert bind_host() == "127.0.0.1"
    assert bind_host("10.0.0.1") == "10.0.0.1"


def test_bind_host_env_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BIND_HOST_ENV, "0.0.0.0")
    assert bind_host() == "0.0.0.0"


def test_empty_bind_host_env_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(BIND_HOST_ENV, "")
    assert bind_host() == "127.0.0.1"


def test_guard_without_heartbeat_is_unhealthy(tmp_path: Path) -> None:
    assert not healthy(tmp_path / "missing")


def test_guard_heartbeat_ages_out(tmp_path: Path) -> None:
    path = tmp_path / "beat"
    beat(path)
    assert healthy(path, max_age_s=60)
    old = time.time() - 300
    os.utime(path, (old, old))
    assert not healthy(path, max_age_s=60)
