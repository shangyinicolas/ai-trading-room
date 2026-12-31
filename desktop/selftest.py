"""``--self-test <report>``: proves an installed copy works, without a broker,
a model or the network. CI runs it on the packaged app of every system."""

import json
import os
import tempfile
import threading
import time
import traceback
import urllib.request
from collections.abc import Callable
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

import webview

from desktop.app import Room, open_window
from desktop.home import (
    APP_DIR_ENV,
    Choice,
    configure,
    free_ports,
    home_of,
    load_choice,
    prepare,
    read_env,
)
from desktop.supervisor import Supervisor


def _wait(what: str, ready: Callable[[], Any], seconds: float) -> Any:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        value = ready()
        if value:
            return value
        time.sleep(0.5)
    raise TimeoutError(what)


def _ask_page(window: webview.Window, script: str) -> Any:
    """The script's answer, or None. A page that is being replaced never
    answers, so the question is dropped and asked again."""
    answer: list[Any] = []
    asking = threading.Thread(
        target=lambda: answer.append(window.evaluate_js(script)), daemon=True
    )
    asking.start()
    asking.join(5)
    return answer[0] if answer else None


class _Client:
    """The backend's API, logged in with the home's own password."""

    def __init__(self, home: Path, port: int) -> None:
        self._base = f"http://127.0.0.1:{port}"
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )
        self.call("/api/login", {"password": read_env(home)["AI_TRADER_WEB_PASSWORD"]})

    def call(self, path: str, body: object = None) -> Any:
        request = urllib.request.Request(
            self._base + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with self._opener.open(request, timeout=20) as reply:
            return json.load(reply)


def _gateway_services() -> str:
    """Gateway, guard and backend as separate programs, on the fake broker."""
    home = home_of("moomoo")
    prepare(home)
    ports = free_ports()
    # "demo" settings keep the fake broker; only the way they run differs.
    configure(home, Choice("demo", "scripted"), ports)
    supervisor = Supervisor(home, ports, with_gateway=True)
    try:
        supervisor.start()
        summary = _Client(home, ports.web).call("/api/summary")
        if summary["broker"] != "fake":
            raise AssertionError(f"unexpected broker {summary['broker']}")
        return f"3 services up, equity {summary['equity_usd']}"
    finally:
        supervisor.stop()


def _window(room: Room, window: webview.Window) -> str:
    """The real window: setup page, start, own login, then a meeting."""
    _wait(
        "the setup page",
        lambda: _ask_page(window, "document.querySelectorAll('input').length"),
        30,
    )
    problem = room.start("demo", "scripted", {})
    if problem:
        raise AssertionError(problem)
    _wait("the services", lambda: room.state()["phase"] == "room", 180)
    _wait(
        "the meeting room page",
        lambda: "Meeting room" in (_ask_page(window, "document.body.innerText") or ""),
        60,
    )
    assert load_choice() is not None
    assert room._ports is not None
    client = _Client(home_of("demo"), room._ports.web)
    meeting = client.call("/api/meetings", {"kind": "premarket"})["meeting_id"]
    events = _wait(
        "a meeting under way",
        lambda: [
            e
            for e in client.call(f"/api/meetings/{meeting}/events?after_seq=0")
            if e["type"] == "speech"
        ],
        120,
    )
    return f"window up, logged in, {len(events)} speeches"


def run(report: Path) -> int:
    result: dict[str, str] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ[APP_DIR_ENV] = folder
        room = Room()
        window = open_window(room)

        def check() -> None:
            try:
                result["services"] = _gateway_services()
                result["window"] = _window(room, window)
                result["result"] = "ok"
            except BaseException:
                result["error"] = traceback.format_exc()
                for log in sorted(Path(folder).rglob("*.log")):
                    text = log.read_text(encoding="utf-8", errors="replace")
                    result[log.name] = text[-3000:]
            finally:
                room._stop()
                # A hung window must not hang the check.
                threading.Timer(20, lambda: os._exit(3)).start()
                window.confirm_close = False
                window.destroy()

        webview.start(check)
        report.write_text(json.dumps(result, indent=1), encoding="utf-8")
    # The timer above is still waiting; leave with the real answer.
    os._exit(0 if result.get("result") == "ok" else 1)
