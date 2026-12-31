"""The app window: setup, start-up progress, then the meeting room."""

import json
import logging
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

import webview

from desktop.home import (
    APP_NAME,
    KEY_NAMES,
    Choice,
    Ports,
    configure,
    free_ports,
    home_of,
    is_listening,
    load_choice,
    prepare,
    read_env,
    save_choice,
    write_env,
)
from desktop.opend import OPEND_PORT, find_opend, launch_opend
from desktop.supervisor import StartError, Supervisor

logger = logging.getLogger("desktop")

_PAGE = Path(__file__).parent / "page" / "setup.html"
_OPEND_DOWNLOAD = "https://www.moomoo.com/download/OpenAPI"
_SOURCE_GATEWAY_PORT = 8766

QUIT_TEXT = (
    "Quit AI Trading Room? Scheduled meetings and automatic stops only work "
    "while the app is running."
)

# Runs in the meeting room page. The app made the password, so it logs in by
# itself; the flag stops a refused password from reloading for ever.
_LOGIN = """
(async () => {
  const me = await fetch("/api/me");
  if (me.status !== 401 || sessionStorage.getItem("appLogin")) return;
  sessionStorage.setItem("appLogin", "1");
  const done = await fetch("/api/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: %s }),
  });
  if (done.ok) location.reload();
})();
"""


class Room:
    """What the app is doing, and the only calls its page can make."""

    def __init__(self) -> None:
        self._phase = "setup"
        self._step = ""
        self._error = ""
        self._supervisor: Supervisor | None = None
        self._ports: Ports | None = None
        self._window: webview.Window | None = None
        self._busy = threading.Lock()
        self.on_change: Callable[[], None] = lambda: None

    # Called by the page -------------------------------------------------

    def state(self) -> dict[str, Any]:
        choice = load_choice()
        shown = choice or Choice()
        return {
            "phase": self._phase,
            "step": self._step,
            "error": self._error,
            "choice": {"broker": shown.broker, "models": shown.models},
            "configured": choice is not None,
            "running": self._supervisor is not None,
            "keys": {
                broker: [k for k in KEY_NAMES if read_env(home_of(broker)).get(k)]
                for broker in ("demo", "moomoo")
            },
            "opend": {
                "running": is_listening(OPEND_PORT),
                "installed": find_opend() is not None,
            },
        }

    def start(self, broker: str, models: str, keys: dict[str, str]) -> str:
        """Save the form and start; the answer is a problem to show, or ""."""
        if self._phase == "starting":
            return ""
        if broker not in ("demo", "moomoo") or models not in ("scripted", "real"):
            return "Choose a broker and how the roles speak."
        choice = Choice(broker, models)
        home = home_of(choice.broker)
        typed = {k: str(v).strip() for k, v in keys.items() if k in KEY_NAMES}
        typed = {k: v for k, v in typed.items() if v}
        have = read_env(home)
        if models == "real" and not typed and not any(have.get(k) for k in KEY_NAMES):
            return "Real models need at least one API key."
        problem = gateway_conflict(choice)
        if problem:
            return problem
        try:
            prepare(home)
            write_env(home, typed)
        except (OSError, ValueError) as error:
            return str(error)
        save_choice(choice)
        self._begin(choice)
        return ""

    def open_setup(self) -> None:
        if self._phase == "room":
            self._show_setup()

    def back_to_room(self) -> None:
        if self._supervisor is not None:
            self._show_room()

    def start_opend(self) -> bool:
        return launch_opend()

    def download_opend(self) -> None:
        webbrowser.open(_OPEND_DOWNLOAD)

    def open_logs(self) -> None:
        choice = load_choice() or Choice()
        open_folder(home_of(choice.broker) / "data" / "logs")

    # Not for the page ---------------------------------------------------
    # pywebview hides names that start with an underscore.

    def _attach(self, window: webview.Window) -> None:
        self._window = window
        window.events.loaded += self._log_in

    def _resume(self) -> None:
        """At launch: go straight to the room when it was set up before."""
        choice = load_choice()
        if choice is None or gateway_conflict(choice):
            return
        self._begin(choice)

    def _begin(self, choice: Choice) -> None:
        self._phase, self._step, self._error = "starting", "", ""
        threading.Thread(target=self._start, args=(choice,), daemon=True).start()

    def _start(self, choice: Choice) -> None:
        with self._busy:
            self._stop()
            home = home_of(choice.broker)
            try:
                prepare(home)
                self._ports = free_ports()
                configure(home, choice, self._ports)
                supervisor = Supervisor(
                    home, self._ports, with_gateway=choice.broker == "moomoo"
                )
                supervisor.start(self._on_step)
            except StartError as error:
                self._fail(str(error))
                return
            except Exception as error:
                logger.exception("could not start")
                self._fail(f"The app could not start: {error}")
                return
            self._supervisor = supervisor
        self._show_room()
        self.on_change()

    def _on_step(self, label: str) -> None:
        self._step = label

    def _fail(self, message: str) -> None:
        self._phase, self._error = "setup", message
        self.on_change()

    def _show_setup(self) -> None:
        self._phase, self._error = "setup", ""
        if self._window is not None:
            self._window.load_html(_PAGE.read_text(encoding="utf-8"))

    def _show_room(self) -> None:
        self._phase = "room"
        if self._window is not None and self._ports is not None:
            self._window.load_url(self._url())

    def _url(self) -> str:
        assert self._ports is not None
        return f"http://127.0.0.1:{self._ports.web}/?app=desktop"

    def _log_in(self) -> None:
        window, choice = self._window, load_choice()
        if self._phase != "room" or window is None or choice is None:
            return
        # Never hand the password to any page but our own.
        if not (window.get_current_url() or "").startswith(self._url()):
            return
        password = read_env(home_of(choice.broker))["AI_TRADER_WEB_PASSWORD"]
        window.evaluate_js(_LOGIN % json.dumps(password))

    def _down(self) -> list[str]:
        return [] if self._supervisor is None else self._supervisor.down()

    def _stop(self) -> None:
        supervisor, self._supervisor = self._supervisor, None
        if supervisor is not None:
            supervisor.stop()


def gateway_conflict(choice: Choice) -> str:
    """Two copies on one moomoo account would each sell the other's shares."""
    if choice.broker == "moomoo" and is_listening(_SOURCE_GATEWAY_PORT):
        return (
            "Another copy of the trading room is already running on this "
            "computer. Stop it before you connect this app to moomoo."
        )
    return ""


def open_folder(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    webbrowser.open(folder.as_uri())


def open_window(room: Room, *, hidden: bool = False) -> webview.Window:
    window = webview.create_window(
        APP_NAME,
        html=_PAGE.read_text(encoding="utf-8"),
        js_api=room,
        width=1440,
        height=920,
        min_size=(420, 600),
        background_color="#0b1220",
        hidden=hidden,
        # Windows keeps running in the tray instead; see tray.py.
        confirm_close=sys.platform == "darwin",
        localization={"global.quitConfirmation": QUIT_TEXT},
    )
    assert window is not None
    room._attach(window)
    return window
