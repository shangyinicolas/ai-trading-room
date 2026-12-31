import subprocess
from pathlib import Path

import pytest

from core.secrets import load_secrets

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_load_secrets_reads_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("ANTHROPIC_API_KEY=test-key-123\n", encoding="utf-8")
    secrets = load_secrets(env_file)
    assert secrets.anthropic_api_key is not None
    assert secrets.anthropic_api_key.get_secret_value() == "test-key-123"
    assert secrets.web_password is None


def test_load_secrets_without_file_uses_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AI_TRADER_WEB_PASSWORD", "from-env")
    secrets = load_secrets(tmp_path / "missing.env")
    assert secrets.web_password is not None
    assert secrets.web_password.get_secret_value() == "from-env"


def test_secret_values_hidden_in_repr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AI_TRADER_SESSION_SECRET", "very-secret-value")
    secrets = load_secrets(tmp_path / "missing.env")
    assert "very-secret-value" not in repr(secrets)
    assert "very-secret-value" not in str(secrets)


def _is_ignored(path: str) -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", path],
        cwd=REPO_ROOT,
        check=False,
    )
    return result.returncode == 0


def test_env_example_is_tracked_and_has_no_values() -> None:
    example = REPO_ROOT / ".env.example"
    lines = [
        line
        for line in example.read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert lines, ".env.example lists no keys"
    for line in lines:
        key, _, value = line.partition("=")
        assert key.isupper()
        assert value == "", f"{key} has a value in .env.example"
    assert not _is_ignored(".env.example")
    assert _is_ignored(".env")
    assert _is_ignored("config/local/broker.yaml")
    assert _is_ignored("data/meetings.db")
    assert _is_ignored("web/node_modules/react/index.js")
