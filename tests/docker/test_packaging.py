"""Static checks of the Docker packaging; Docker itself is not needed.

compose.yaml and the Dockerfile are read as text. Whether the image builds and
the containers run is verified by hand (docs/docker.md).
"""

import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
SERVICES: dict[str, dict[str, Any]] = COMPOSE["services"]
APP_SERVICES = ("backend-sim", "backend", "broker", "guard")
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = [
    line.strip()
    for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
]
SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD)", re.IGNORECASE)


def _profile_members(profile: str) -> set[str]:
    return {
        name for name, service in SERVICES.items() if profile in service["profiles"]
    }


def test_compose_has_no_obsolete_version_key() -> None:
    assert "version" not in COMPOSE


def test_profiles_split_the_stages() -> None:
    assert _profile_members("sim") == {"backend-sim"}
    assert _profile_members("full") == {"backend", "broker", "guard"}
    assert _profile_members("tailscale") == {"tailscale"}
    assert all("profiles" in service for service in SERVICES.values())


def test_sim_runs_the_embedded_fake_broker() -> None:
    assert SERVICES["backend-sim"]["command"] == [
        "python",
        "-m",
        "backend",
        "--embedded-fake-broker",
    ]
    assert "--embedded-fake-broker" not in SERVICES["backend"]["command"]


@pytest.mark.parametrize("name", APP_SERVICES)
def test_commands_name_real_entry_points(name: str) -> None:
    command = SERVICES[name]["command"]
    assert command[:2] == ["python", "-m"]
    module = command[2]
    assert importlib.util.find_spec(f"{module}.__main__") is not None


@pytest.mark.parametrize("name", APP_SERVICES)
def test_app_service_basics(name: str) -> None:
    service = SERVICES[name]
    assert service["env_file"] == ".env"
    assert service["restart"] == "unless-stopped"
    assert service["healthcheck"]["test"]
    assert service["logging"]["driver"] == "json-file"
    assert {"max-size", "max-file"} <= set(service["logging"]["options"])
    assert service["deploy"]["resources"]["limits"]["memory"]


def test_tailscale_basics() -> None:
    service = SERVICES["tailscale"]
    assert service["restart"] == "unless-stopped"
    assert service["healthcheck"]["test"]
    assert service["environment"]["TS_AUTHKEY"] == "${TS_AUTHKEY:-}"


def test_no_secret_value_inline() -> None:
    for service in SERVICES.values():
        for key, value in service.get("environment", {}).items():
            if SECRET_NAME.search(key):
                assert str(value).startswith("${"), f"{key} must come from .env"
    assert "TS_AUTHKEY=" in (ROOT / ".env.example").read_text(encoding="utf-8")


def _mounts(name: str) -> list[str]:
    return SERVICES[name].get("volumes", [])


@pytest.mark.parametrize("name", ["broker", "guard"])
def test_config_local_is_read_only_for_broker_and_guard(name: str) -> None:
    assert "./config/local:/app/config/local:ro" in _mounts(name)


def test_backend_config_local_is_writable_on_purpose() -> None:
    # The settings and roles pages save into config/local.
    for name in ("backend", "backend-sim"):
        assert "./config/local:/app/config/local" in _mounts(name)


def test_data_lives_in_named_volumes_with_one_writer_each() -> None:
    named = set(COMPOSE["volumes"])
    writers: dict[str, list[str]] = {}
    for name in APP_SERVICES:
        data = [m for m in _mounts(name) if m.endswith(":/app/data")]
        assert len(data) == 1, name
        volume = data[0].split(":")[0]
        assert volume in named, f"{name} data must be a named volume"
        assert not volume.startswith((".", "/")), "no bind mounts for SQLite"
        writers.setdefault(volume, []).append(name)
    # backend-sim and backend never run together (different profiles).
    assert writers["backend_data"] == ["backend-sim", "backend"]
    assert writers["broker_data"] == ["broker"]
    assert writers["guard_data"] == ["guard"]


def test_backend_is_published_on_loopback_only() -> None:
    for name in ("backend", "backend-sim"):
        ports = SERVICES[name]["ports"]
        assert ports == ["127.0.0.1:8000:8000"]
    for name in ("broker", "guard", "tailscale"):
        assert "ports" not in SERVICES[name]


def test_listening_inside_the_container_is_explicit() -> None:
    for name in ("backend", "backend-sim", "broker"):
        assert SERVICES[name]["environment"]["AI_TRADER_BIND_HOST"] == "0.0.0.0"


def test_broker_reaches_opend_on_the_host() -> None:
    assert "host.docker.internal:host-gateway" in SERVICES["broker"]["extra_hosts"]
    assert "opend" not in {name.lower() for name in SERVICES}


def test_full_stage_waits_for_a_healthy_broker() -> None:
    for name in ("backend", "guard"):
        assert SERVICES[name]["depends_on"]["broker"]["condition"] == "service_healthy"


def test_no_latest_tags() -> None:
    images = [s["image"] for s in SERVICES.values()]
    assert all(":" in image and not image.endswith(":latest") for image in images)
    froms = re.findall(r"^FROM (\S+)", DOCKERFILE, re.MULTILINE)
    copy_froms = re.findall(r"--from=(\S+)", DOCKERFILE)
    for ref in [*froms, *copy_froms]:
        if ref in ("web", "runtime"):
            continue
        assert ":" in ref, ref
        assert not ref.endswith(":latest"), ref


def test_dockerfile_is_multistage_and_matches_the_python_version() -> None:
    assert re.search(r"^FROM node:\S+ AS web", DOCKERFILE, re.MULTILINE)
    pinned = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    python_from = rf"^FROM python:{re.escape(pinned)}\.\d+-slim\S* "
    assert re.search(python_from, DOCKERFILE, re.MULTILINE)
    assert "uv sync --frozen --no-dev" in DOCKERFILE
    assert "RUN npm install" in DOCKERFILE
    assert "COPY --from=web /web/dist ./web/dist" in DOCKERFILE


def test_dockerfile_runs_non_root_with_timezone_set() -> None:
    users = re.findall(r"^USER (\S+)", DOCKERFILE, re.MULTILINE)
    assert users
    assert users[-1] not in ("root", "0")
    assert re.search(r"^ENV TZ=America/New_York", DOCKERFILE, re.MULTILINE)
    assert "tzdata" in DOCKERFILE


def test_dockerfile_never_copies_secrets_or_data() -> None:
    copies = re.findall(r"^COPY (?:--from=\S+ )?(.+)$", DOCKERFILE, re.MULTILINE)
    forbidden = (".env", "config/local", "data", ".git", ".venv", "node_modules")
    for line in copies:
        sources = line.split()[:-1]
        for source in sources:
            normal = source.removeprefix("./").rstrip("/")
            assert normal not in (".", *forbidden), line
            assert not normal.startswith(tuple(f"{f}/" for f in forbidden)), line
            assert not normal.endswith(".env"), line
    assert "COPY config ./config" in DOCKERFILE  # example files; local is ignored


@pytest.mark.parametrize(
    "entry",
    [
        ".env",
        ".env.*",
        "config/local",
        "data",
        ".venv",
        "node_modules",
        ".git",
        "__pycache__",
        "*.db",
        "*.sqlite*",
        "logs",
        ".superpowers",
    ],
)
def test_dockerignore_has_the_critical_entries(entry: str) -> None:
    assert entry in DOCKERIGNORE


def test_dockerignore_keeps_the_prompt_and_skill_markdown() -> None:
    assert not any(line.endswith(".md") for line in DOCKERIGNORE)
    assert "prompts" not in DOCKERIGNORE
    assert "skills" not in DOCKERIGNORE


def test_dockerfile_copies_every_runtime_folder() -> None:
    # Runtime packages and data folders must be copied (docs, tests, scripts are not).
    for folder in (
        "backend",
        "core",
        "guard",
        "mcp_servers",
        "meeting",
        "newswatch",
        "notify",
        "prompts",
        "reflection",
        "scheduler",
        "sim",
        "sizing",
        "skills",
        "strategylab",
        "trackrecord",
        "universe",
    ):
        assert f"COPY {folder} ./{folder}" in DOCKERFILE
        assert (ROOT / folder).is_dir()


def test_example_env_has_no_values() -> None:
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            assert line.split("=", 1)[1] == "", line


def test_tailscale_serve_config_targets_the_backend() -> None:
    import json

    config = json.loads(
        (ROOT / "deploy" / "tailscale-serve.json").read_text(encoding="utf-8")
    )
    handlers = next(iter(config["Web"].values()))["Handlers"]
    assert handlers["/"]["Proxy"] == "http://backend:8000"
    assert SERVICES["backend-sim"]["networks"]["default"]["aliases"] == ["backend"]
