import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from core.paths import CODE_ROOT, HOME_ENV
from desktop.home import Ports
from desktop.service import main as run_service
from desktop.supervisor import StartError, Supervisor, service_env

PORTS = Ports(9001, 9002, 9003)


def _supervisor(home: Path, *, with_gateway: bool = True) -> Supervisor:
    supervisor = Supervisor(home, PORTS, with_gateway=with_gateway)
    for service in supervisor.services:
        service.is_ready = lambda _: True
    return supervisor


@pytest.fixture
def idle_services(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every service is a program that waits, as the real ones do."""
    monkeypatch.setattr(
        "desktop.supervisor.service_command",
        lambda: [sys.executable, "-c", "import time; time.sleep(60)"],
    )


def test_services_get_only_the_keys_typed_into_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key-for-something-else")
    monkeypatch.setenv("AI_TRADER_BIND_HOST", "0.0.0.0")
    env = {k.upper(): v for k, v in service_env(tmp_path, tmp_path / "stop").items()}
    assert "ANTHROPIC_API_KEY" not in env
    assert "AI_TRADER_BIND_HOST" not in env
    assert env[HOME_ENV] == str(tmp_path)


def test_the_demo_runs_no_gateway_or_guard(tmp_path: Path) -> None:
    demo = Supervisor(tmp_path, PORTS, with_gateway=False)
    assert [s.name for s in demo.services] == ["backend"]
    assert "--embedded-fake-broker" in demo.services[0].args
    full = Supervisor(tmp_path, PORTS, with_gateway=True)
    assert [s.name for s in full.services] == ["broker", "guard", "backend"]
    assert "--embedded-fake-broker" not in full.services[-1].args


@pytest.mark.usefixtures("idle_services")
def test_a_dead_gateway_comes_back_with_a_new_backend(tmp_path: Path) -> None:
    supervisor = _supervisor(tmp_path)
    broker, guard, backend = supervisor.services
    try:
        for service in supervisor.services:
            supervisor._launch(service)
        guard_process = guard.process
        assert broker.process is not None
        broker.process.kill()
        broker.process.wait()
        now = time.time()
        supervisor.check(now)
        assert supervisor.down() == ["broker gateway", "meeting room"]
        supervisor.check(now + 60)
        assert supervisor.down() == []
        assert guard.process is guard_process
        assert backend.process is not None
    finally:
        for service in supervisor.services:
            supervisor._kill(service)


@pytest.mark.usefixtures("idle_services")
def test_a_guard_that_hangs_is_replaced(tmp_path: Path) -> None:
    supervisor = _supervisor(tmp_path)
    guard = supervisor.services[1]
    try:
        for service in supervisor.services:
            supervisor._launch(service)
        first = guard.process
        supervisor.check(time.time() + 60)
        assert guard.process is first
        supervisor.check(time.time() + 300)
        assert guard.process is None
    finally:
        for service in supervisor.services:
            supervisor._kill(service)


def test_a_service_that_ends_at_once_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "desktop.supervisor.service_command",
        lambda: [sys.executable, "-c", "print('why it failed')"],
    )
    supervisor = Supervisor(tmp_path, PORTS, with_gateway=False)
    supervisor.services[0].is_ready = lambda _: False
    with pytest.raises(StartError, match=r"meeting room .*backend\.log"):
        supervisor.start()
    log = supervisor.log_of(supervisor.services[0])
    assert "why it failed" in log.read_text(encoding="utf-8")


def test_the_service_program_runs_nothing_else() -> None:
    with pytest.raises(SystemExit, match="usage"):
        run_service(["-m", "http.server"])


@pytest.mark.parametrize("how", ["asked", "app gone"])
def test_a_service_ends_when_asked_or_when_the_app_is_gone(
    tmp_path: Path, how: str
) -> None:
    stop_file = tmp_path / "stop"
    done = tmp_path / "done"
    service = (
        "import asyncio, pathlib, sys, threading\n"
        "from desktop.service import _stop_when_asked\n"
        "stop, done, up = map(pathlib.Path, sys.argv[1:4])\n"
        "watch = (stop, int(sys.argv[4]))\n"
        "threading.Thread(target=_stop_when_asked, args=watch, daemon=True).start()\n"
        "async def main():\n"
        "    up.touch()\n"
        "    try:\n"
        "        await asyncio.sleep(60)\n"
        "    finally:\n"
        "        done.touch()\n"
        "try:\n"
        "    asyncio.run(main())\n"
        "except KeyboardInterrupt:\n"
        "    pass\n"
    )
    up = tmp_path / "up"
    leave = tmp_path / "leave"
    app = (
        "import os, pathlib, subprocess, sys, time\n"
        "leave, *service = sys.argv[1:]\n"
        "subprocess.Popen([sys.executable, '-c', *service, str(os.getpid())])\n"
        "while not pathlib.Path(leave).exists():\n"
        "    time.sleep(0.1)\n"
        "os._exit(0)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", app]
        + [str(p) for p in (leave, service, stop_file, done, up)],
        cwd=CODE_ROOT,
    )
    try:
        _until(up.exists)
        if how == "asked":
            stop_file.touch()
        else:
            leave.touch()
            # On Unix an ended program stays listed until its parent collects it.
            process.wait(10)
        _until(done.exists)
    finally:
        leave.touch()
        stop_file.touch()
        process.wait(10)


def _until(ready: Callable[[], bool], seconds: float = 25) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if ready():
            return
        time.sleep(0.1)
    raise AssertionError("it did not happen in time")
