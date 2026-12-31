"""Refuse a commit or push that carries a secret or a local-only file.

Run by pre-commit: on commit it reads the staged changes; on push (where
pre-commit sets PRE_COMMIT_FROM_REF and PRE_COMMIT_TO_REF) it reads the whole
range being pushed. It only looks at lines being added, so an old secret that
was already removed does not block a fix. Never prints a secret: a finding
shows the file, the line number and the rule, not the matched text.

A line that must hold a secret-looking value on purpose (a test fixture) can
end with ``secret-scan: ignore``.
"""

import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

IGNORE_MARKER = "secret-scan: ignore"

FORBIDDEN_PATHS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(^|/)\.env($|\.(?!example$))"), "a .env file (only .env.example)"),
    (re.compile(r"(^|/)config/local/"), "local config (config/local/)"),
    (re.compile(r"(^|/)data/backup"), "a data backup folder"),
    (re.compile(r"\.(db|db-wal|db-shm|sqlite|sqlite3)$"), "a database file"),
    (re.compile(r"(^|/)STOP$"), "the STOP switch file"),
    (re.compile(r"\.(pem|key|p12|pfx)$"), "a key or certificate file"),
    (re.compile(r"(^|/)id_(rsa|ed25519|ecdsa)$"), "an SSH private key"),
)

SKIPPED_FOR_CONTENT = ("uv.lock", "package-lock.json")

_SECRET_NAMES = (
    "ANTHROPIC_API_KEY|OPENAI_API_KEY|GEMINI_API_KEY|DEEPSEEK_API_KEY|"
    "ALPACA_KEY_ID|ALPACA_SECRET|PUSHPLUS_TOKEN|TELEGRAM_BOT_TOKEN|"
    "TELEGRAM_CHAT_ID|AI_TRADER_WEB_PASSWORD|AI_TRADER_SESSION_SECRET|TS_AUTHKEY"
)
_PLACEHOLDER = re.compile(
    r"fake|dummy|test|example|placeholder|changeme|xxx|your[-_ ]|<.*>|\$\{|\$[A-Z]",
    re.IGNORECASE,
)

CONTENT_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"), "an Anthropic API key"),
    (re.compile(r"sk-(proj-)?[A-Za-z0-9_-]{32,}"), "an OpenAI-style API key"),
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"), "a Telegram bot token"),
    (re.compile(r"tskey-[a-z]+-[A-Za-z0-9-]{10,}"), "a Tailscale key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key block"),
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "a Google API key"),
)
_ASSIGNMENT = re.compile(rf"\b(?:{_SECRET_NAMES})\b\s*[=:]\s*[\"']?([^\s\"'#]{{8,}})")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
_SAFE_EMAIL_DOMAINS = re.compile(
    r"(^|\.)(example\.(com|org|net)|[a-z]+\.test|invalid|localhost|"
    r"anthropic\.com|users\.noreply\.github\.com)$"
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int | None
    rule: str

    def __str__(self) -> str:
        where = self.path if self.line is None else f"{self.path}:{self.line}"
        return f"{where}: {self.rule}"


def forbidden_path(path: str) -> str | None:
    for pattern, why in FORBIDDEN_PATHS:
        if pattern.search(path):
            return why
    return None


def scan_line(line: str) -> str | None:
    """The rule an added line breaks, or None."""
    if IGNORE_MARKER in line:
        return None
    for pattern, why in CONTENT_RULES:
        if pattern.search(line):
            return why
    assigned = _ASSIGNMENT.search(line)
    if assigned and not _PLACEHOLDER.search(assigned.group(1)):
        return "a secret value next to its setting name"
    for email in _EMAIL.finditer(line):
        if not _SAFE_EMAIL_DOMAINS.search(email.group(1).lower()):
            return "an email address"
    return None


def scan_diff(diff: str) -> list[Finding]:
    """Findings in the added lines of a ``git diff`` (zero-context unified)."""
    findings: list[Finding] = []
    path: str | None = None
    line_no = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            target = raw[4:]
            path = None if target == "/dev/null" else target.removeprefix("b/")
            continue
        if raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            line_no = int(match.group(1)) - 1 if match else 0
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            line_no += 1
            if path is None or path.endswith(SKIPPED_FOR_CONTENT):
                continue
            rule = scan_line(raw[1:])
            if rule is not None:
                findings.append(Finding(path, line_no, rule))
    return findings


def scan_paths(paths: Iterable[str]) -> list[Finding]:
    found: list[Finding] = []
    for path in paths:
        why = forbidden_path(path)
        if why is not None:
            found.append(Finding(path, None, why))
    return found


def _git(*args: str) -> str:
    done = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", check=True
    )
    return done.stdout


def _range() -> str | None:
    start = os.environ.get("PRE_COMMIT_FROM_REF")
    end = os.environ.get("PRE_COMMIT_TO_REF")
    if not start or not end:
        return None
    if set(start) == {"0"}:  # a new branch: compare with the base branch
        start = "origin/dev-release"
    return f"{start}...{end}"


def collect() -> Iterator[Finding]:
    span = _range()
    base = ["diff", "--cached"] if span is None else ["diff", span]
    names = _git(*base, "--name-only", "--diff-filter=AMR").splitlines()
    yield from scan_paths(names)
    yield from scan_diff(_git(*base, "--unified=0", "--no-color", "--diff-filter=AMR"))


def main() -> int:
    findings = list(collect())
    if not findings:
        return 0
    print("secret-scan: refusing, nothing was committed or pushed.", file=sys.stderr)
    for finding in findings:
        print(f"  {finding}", file=sys.stderr)
    print(
        "Remove it (and rotate the secret if it was real). A deliberate test "
        f"fixture can end its line with '{IGNORE_MARKER}'.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
