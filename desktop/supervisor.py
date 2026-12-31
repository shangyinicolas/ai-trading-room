"""Starts the services in order, restarts one that dies, and stops them all."""

import contextlib
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from core.bind import BIND_HOST_ENV
from core.paths import CODE_ROOT, HOME_ENV
from core.secrets import Secrets
from desktop.home import Ports, is_listening
from desktop.service import APP_PID_ENV, STOP_FILE_ENV

logger = logging.getLogger("desktop")

_GUARD_STALL_S = 120.0
_BACKOFF_S = (2.0, 5.0, 15.0, 30.0, 60.0)
_STEADY_S = 300.0
_LOG_LIMIT = 5_000_000


class StartError(Exception):
    """A service did not come up; the message says which and where its log is."""


@dataclass
class Service:
    name: str
    label: str
    args: tuple[str, ...]
    is_ready: Callable[[float], bool]
    """Called with the start time until it answers True."""
    timeout_s: float
    process: "subprocess.Popen[bytes] | None" = None
    started: float = 0.0
    failures: int = 0
    retry_at: float = field(default=0.0)


def service_command() -> list[str]:
    if getattr(sys, "frozen", False):
        name = "trading-room-service"
        suffix = ".exe" if sys.platform == "win32" else ""
        return [str(Path(sys.executable).with_name(name + suffix))]
    return [sys.executable, "-m", "desktop.service"]


def service_env(home: Path, stop_file: Path) -> dict[str, str]:
    """This computer's environment without its own keys: only what the owner
    typed into the app is used, never a key set for something else."""
    ours = {
        str(info.validation_alias).upper()
        for info in Secrets.model_fields.values()
        if info.validation_alias
    } | {BIND_HOST_ENV}
    env = {k: v for k, v in os.environ.items() if k.upper() not in ours}
    return env | {
        HOME_ENV: str(home),
        STOP_FILE_ENV: str(stop_file),
        APP_PID_ENV: str(os.getpid()),
        # numpy reserves memory for every CPU thread in each process otherwise.
        "OPENBLAS_NUM_THREADS": "1",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
    }


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2) as reply:
            return reply.status == 200
    except (OSError, urllib.error.URLError):
        return False


class Supervisor:
    def __init__(self, home: Path, ports: Ports, *, with_gateway: bool) -> None:
        self._home = home
        self._stop_file = home / "data" / "stop-services"
        self._heartbeat = home / "data" / "guard-heartbeat"
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._watcher: threading.Thread | None = None
        backend = Service(
            "backend",
            "meeting room",
            ("-m", "backend", *(() if with_gateway else ("--embedded-fake-broker",))),
            lambda _: _answers(f"http://127.0.0.1:{ports.web}/api/health"),
            150,
        )
        gateway = Service(
            "broker",
            "broker gateway",
            ("-m", "mcp_servers.broker"),
            lambda _: is_listening(ports.readonly) and is_listening(ports.trading),
            90,
        )
        guard = Service("guard", "guard", ("-m", "guard"), self._guard_beats, 120)
        self.services = [gateway, guard, backend] if with_gateway else [backend]

    def _guard_beats(self, since: float) -> bool:
        try:
            beat = self._heartbeat.stat().st_mtime
        except OSError:
            return False
        return beat >= since and time.time() - beat <= _GUARD_STALL_S

    def start(self, on_step: Callable[[str], None] = lambda _: None) -> None:
        """Start everything in order; on failure stop what did start."""
        self._stopping.clear()
        self._stop_file.unlink(missing_ok=True)
        try:
            for service in self.services:
                on_step(service.label)
                self._launch(service)
                self._wait(service)
        except BaseException:
            self.stop()
            raise
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()

    def log_of(self, service: Service) -> Path:
        return self._home / "data" / "logs" / f"{service.name}.log"

    def _launch(self, service: Service) -> None:
        log = self.log_of(service)
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > _LOG_LIMIT:
            log.replace(log.with_suffix(".old.log"))
        service.started = time.time()
        with log.open("ab") as out:
            service.process = subprocess.Popen(
                [*service_command(), *service.args],
                cwd=CODE_ROOT,
                env=service_env(self._home, self._stop_file),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                start_new_session=sys.platform != "win32",
            )
        logger.info("%s started (pid %s)", service.name, service.process.pid)

    def _wait(self, service: Service) -> None:
        until = time.monotonic() + service.timeout_s
        while time.monotonic() < until and not self._stopping.is_set():
            assert service.process is not None
            if service.process.poll() is not None:
                break
            # Whole seconds: some file systems round a file's time down.
            if service.is_ready(int(service.started)):
                return
            time.sleep(0.5)
        raise StartError(
            f"The {service.label} did not start. Its log is {self.log_of(service)}"
        )

    def _watch(self) -> None:
        while not self._stopping.wait(2):
            with self._lock:
                if not self._stopping.is_set():
                    self.check(time.time())

    def check(self, now: float) -> None:
        """Restart what died. A new gateway also needs a new backend, whose
        connection to the old one is lost; the guard reconnects by itself."""
        for service in self.services:
            process = service.process
            if process is None:
                if now >= service.retry_at:
                    self._launch(service)
                continue
            stalled = (
                service.name == "guard"
                and now - service.started > service.timeout_s
                and not self._guard_beats(service.started)
            )
            if process.poll() is None and not stalled:
                if service.failures and now - service.started > _STEADY_S:
                    service.failures = 0
                continue
            logger.error("%s stopped working; starting it again", service.name)
            self._kill(service)
            wait = _BACKOFF_S[min(service.failures, len(_BACKOFF_S) - 1)]
            service.failures += 1
            service.retry_at = now + wait
            if service.name == "broker":
                backend = self.services[-1]
                self._kill(backend)
                backend.retry_at = now + wait + 5

    def down(self) -> list[str]:
        """The services that are not running right now."""
        return [
            s.label
            for s in self.services
            if s.process is None or s.process.poll() is not None
        ]

    def stop(self) -> None:
        """Ask every service to end, then end what is left."""
        self._stopping.set()
        with self._lock:
            running = [s for s in self.services if s.process is not None]
            if running:
                self._stop_file.parent.mkdir(parents=True, exist_ok=True)
                self._stop_file.touch()
            until = time.monotonic() + 12
            for service in running:
                assert service.process is not None
                try:
                    service.process.wait(max(0.1, until - time.monotonic()))
                except subprocess.TimeoutExpired:
                    logger.warning("%s did not stop in time", service.name)
                self._kill(service)
            self._stop_file.unlink(missing_ok=True)

    def _kill(self, service: Service) -> None:
        process, service.process = service.process, None
        if process is None or process.poll() is not None:
            return
        if sys.platform == "win32":
            taskkill = Path(os.environ["SYSTEMROOT"]) / "System32" / "taskkill.exe"
            subprocess.run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
        process.wait(10)
