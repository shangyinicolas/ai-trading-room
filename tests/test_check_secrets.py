"""The secret scan: it must catch real-looking secrets and local files, and
must not block the placeholders and fixtures the repo legitimately holds."""

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_secrets", Path(__file__).parent.parent / "scripts" / "check_secrets.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)

# Built from pieces so this file itself holds no secret-shaped text.
_ANTHROPIC = "sk-" + "ant-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
_TELEGRAM = "123456789" + ":" + "A" * 35
_TAILSCALE = "tskey-" + "auth-" + "abcdef123456"
_CHAT_ASSIGNED = "TELEGRAM_CHAT_ID=" + "5550001111"
_ALPACA_ASSIGNED = "ALPACA_SECRET = " + "'q8Zr3nW5yT1uP7vK'"
_EMAIL_CONTACT = "contact: someone.real@" + "gmail.com"
_EMAIL_ADDED = "+maintainer = 'someone.real@" + "gmail.com'\n"


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "web/.env.production",
        "config/local/newswatch.yaml",
        "data/backup-2026-12-05/meetings.db",
        "data/meetings.db",
        "anything.db-wal",
        "STOP",
        "keys/server.pem",
        "id_ed25519",
    ],
)
def test_forbidden_paths_are_refused(path: str) -> None:
    assert check.forbidden_path(path) is not None


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",
        "config/newswatch.example.yaml",
        "tests/data/prices.json",
        "docs/stop-rules.md",
        "newswatch/store.py",
    ],
)
def test_ordinary_paths_pass(path: str) -> None:
    assert check.forbidden_path(path) is None


@pytest.mark.parametrize(
    ("line", "rule"),
    [
        (f"key = '{_ANTHROPIC}'", "Anthropic"),
        (f"token: {_TELEGRAM}", "Telegram"),
        (f"auth {_TAILSCALE}", "Tailscale"),
        ("-----BEGIN " + "RSA PRIVATE KEY-----", "private key"),
        (_CHAT_ASSIGNED, "next to its setting name"),
        (_ALPACA_ASSIGNED, "next to its setting name"),
        (_EMAIL_CONTACT, "email"),
    ],
)
def test_secret_shapes_are_caught(line: str, rule: str) -> None:
    found = check.scan_line(line)
    assert found is not None
    assert rule in found


@pytest.mark.parametrize(
    "line",
    [
        "ANTHROPIC_API_KEY=",
        "ANTHROPIC_API_KEY=fake-key-for-tests",
        "TELEGRAM_BOT_TOKEN=<your token here>",
        "PUSHPLUS_TOKEN=${PUSHPLUS_TOKEN}",
        "env_name = 'ALPACA_SECRET'",
        'contact="Jane Doe jane@example.test"',
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "mail: user@users.noreply.github.com",
        f"fixture = '{_ANTHROPIC}'  # secret-scan: ignore",
        "plain text with no secrets at all",
    ],
)
def test_placeholders_and_fixtures_pass(line: str) -> None:
    assert check.scan_line(line) is None


def test_diff_scan_reports_file_and_line_but_never_the_secret() -> None:
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -10,0 +11,3 @@\n"
        "+x = 1\n"
        f"+key = '{_ANTHROPIC}'\n"
        "+y = 2\n"
    )
    findings = check.scan_diff(diff)
    assert [(f.path, f.line) for f in findings] == [("app.py", 12)]
    assert _ANTHROPIC not in str(findings[0])


def test_diff_scan_only_looks_at_added_lines_and_skips_lockfiles() -> None:
    diff = (
        "+++ b/app.py\n"
        "@@ -1,1 +1,0 @@\n"
        f"-key = '{_ANTHROPIC}'\n"
        "+++ b/uv.lock\n"
        "@@ -0,0 +1,1 @@\n" + _EMAIL_ADDED
    )
    assert check.scan_diff(diff) == []


def test_deleted_file_is_not_scanned() -> None:
    diff = "+++ /dev/null\n@@ -1,1 +0,0 @@\n-gone\n"
    assert check.scan_diff(diff) == []
