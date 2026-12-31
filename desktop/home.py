"""The app's own files: settings, keys and data, outside the installed program.

Each broker choice gets a complete home of its own, so demo trades never share
a database with a moomoo account.
"""

import json
import os
import secrets
import shutil
import socket
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from ruamel.yaml import YAML

from core.paths import CODE_ROOT

Broker = Literal["demo", "moomoo"]
Models = Literal["scripted", "real"]

APP_NAME = "AI Trading Room"
APP_DIR_ENV = "AI_TRADER_DESKTOP_DIR"
KEY_NAMES = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "DEEPSEEK_API_KEY",
)
_GENERATED = (
    "AI_TRADER_WEB_PASSWORD",
    "AI_TRADER_SESSION_SECRET",
    "BROKER_TRADING_TOKEN",
)
_COPIED = ("prompts", "skills")
# Not the ports of a copy run from source, so both can be on one computer.
_PORTS = (8040, 8045, 8046)


@dataclass(frozen=True)
class Choice:
    """What the setup page asks."""

    broker: Broker = "demo"
    models: Models = "scripted"


@dataclass(frozen=True)
class Ports:
    web: int
    readonly: int
    trading: int


def app_dir() -> Path:
    override = os.environ.get(APP_DIR_ENV)
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / APP_NAME


def home_of(broker: Broker) -> Path:
    return app_dir() / broker


def load_choice() -> Choice | None:
    """The saved choice, or None before the first setup."""
    try:
        saved = json.loads((app_dir() / "app.json").read_text(encoding="utf-8"))
        broker, models = saved["broker"], saved["models"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if broker not in ("demo", "moomoo") or models not in ("scripted", "real"):
        return None
    return Choice(broker, models)


def save_choice(choice: Choice) -> None:
    app_dir().mkdir(parents=True, exist_ok=True)
    (app_dir() / "app.json").write_text(json.dumps(asdict(choice)), encoding="utf-8")


def prepare(home: Path) -> None:
    """Bring a home up to this version; the user's own settings stay as they are."""
    local = home / "config" / "local"
    local.mkdir(parents=True, exist_ok=True)
    (home / "data" / "logs").mkdir(parents=True, exist_ok=True)
    for folder in _COPIED:
        # Edited prompts live in config/local, so these can be replaced.
        shutil.copytree(CODE_ROOT / folder, home / folder, dirs_exist_ok=True)
    for example in (CODE_ROOT / "config").glob("*.example.yaml"):
        shutil.copyfile(example, home / "config" / example.name)
        own = local / example.name.replace(".example", "")
        if not own.exists():
            shutil.copyfile(example, own)
    have = read_env(home)
    write_env(
        home,
        {name: secrets.token_urlsafe(32) for name in _GENERATED if not have.get(name)},
    )


def read_env(home: Path) -> dict[str, str]:
    path = home / ".env"
    if not path.is_file():
        return {}
    pairs = (
        line.split("=", 1)
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {name.strip(): value.strip() for name, value in pairs}


def write_env(home: Path, updates: Mapping[str, str]) -> None:
    """Set values in ``.env``, keeping every other line."""
    for name, value in updates.items():
        if any(c in value for c in "\r\n'\"\\#$ "):
            raise ValueError(f"{name} contains a character a key cannot have")
    path = home / ".env"
    source = path if path.is_file() else CODE_ROOT / ".env.example"
    left = dict(updates)
    lines: list[str] = []
    for line in source.read_text(encoding="utf-8").splitlines():
        name = line.split("=", 1)[0].strip()
        lines.append(f"{name}={left.pop(name)}" if name in left else line)
    lines += [f"{name}={value}" for name, value in left.items()]
    # Created private first, so the keys are never readable by others.
    fresh = path.with_name(".env.new")
    fresh.unlink(missing_ok=True)
    with os.fdopen(
        os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600),
        "w",
        encoding="utf-8",
    ) as out:
        out.write("\n".join(lines) + "\n")
    fresh.replace(path)


def _edit(path: Path, values: Mapping[str, Any]) -> None:
    """Set top-level values in a settings file, keeping its comments."""
    yaml = YAML()
    yaml.preserve_quotes = True
    data = yaml.load(path.read_text(encoding="utf-8"))
    if all(data.get(key) == value for key, value in values.items()):
        return
    data.update(values)
    with path.open("w", encoding="utf-8", newline="\n") as out:
        yaml.dump(data, out)


def configure(home: Path, choice: Choice, ports: Ports) -> None:
    """Write what the setup page decides; everything else is left alone."""
    local = home / "config" / "local"
    readonly = f"http://127.0.0.1:{ports.readonly}/mcp"
    trading = f"http://127.0.0.1:{ports.trading}/mcp"
    _edit(
        local / "backend.yaml",
        {
            "port": ports.web,
            "broker_readonly_url": readonly,
            "broker_trading_url": trading,
            "llm": "real" if choice.models == "real" else "fake",
        },
    )
    _edit(
        local / "guard.yaml",
        {"broker_readonly_url": readonly, "broker_trading_url": trading},
    )
    is_moomoo = choice.broker == "moomoo"
    _edit(
        local / "data.yaml",
        {"broker_readonly_url": readonly, "moomoo_enabled": is_moomoo},
    )
    broker: dict[str, Any] = {
        "readonly_port": ports.readonly,
        "trading_port": ports.trading,
        "adapter": "moomoo" if is_moomoo else "fake",
    }
    current = YAML().load((local / "broker.yaml").read_text(encoding="utf-8"))
    if is_moomoo and not current.get("moomoo"):
        # Paper trading. An owner who edited this section keeps their version.
        broker["moomoo"] = {
            "host": "127.0.0.1",
            "port": 11111,
            "trd_env": "SIMULATE",
        }
    _edit(local / "broker.yaml", broker)


def is_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def free_ports() -> Ports:
    """The usual ports, or free ones where another program has them."""
    chosen: list[int] = []
    held: list[socket.socket] = []
    try:
        for wanted in _PORTS:
            for port in (wanted, 0):
                probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    probe.bind(("127.0.0.1", port))
                except OSError:
                    probe.close()
                    continue
                held.append(probe)
                chosen.append(probe.getsockname()[1])
                break
    finally:
        for probe in held:
            probe.close()
    return Ports(*chosen)
