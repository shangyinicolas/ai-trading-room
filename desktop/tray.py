"""Windows: closing the window keeps the app running in the notification area."""

import ctypes
import sys
import threading

import webview

from desktop.app import QUIT_TEXT, Room
from desktop.home import APP_NAME

_YES = 6
_YES_NO_WARNING_TOPMOST = 0x4 | 0x30 | 0x40000


class Tray:
    def __init__(self, room: Room, window: webview.Window, icon_path: str) -> None:
        import pystray
        from PIL import Image

        self._room, self._window = room, window
        self._quitting = False
        self._told = False
        self._icon = pystray.Icon(
            APP_NAME,
            Image.open(icon_path),
            APP_NAME,
            pystray.Menu(
                pystray.MenuItem("Open", self._open, default=True),
                pystray.MenuItem("Setup", self._setup),
                pystray.MenuItem("Logs", lambda: room.open_logs()),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", self._quit),
            ),
        )
        window.events.closing += self._on_closing

    def start(self) -> None:
        self._icon.run_detached()
        threading.Thread(target=self._watch, daemon=True).start()

    def stop(self) -> None:
        self._icon.stop()

    def _open(self) -> None:
        self._window.show()
        self._window.restore()

    def _setup(self) -> None:
        self._open()
        self._room.open_setup()

    def _on_closing(self) -> bool:
        if self._quitting:
            return True
        self._window.hide()
        if not self._told:
            self._told = True
            self._icon.notify(
                "Still running here. Right-click this icon to quit.", APP_NAME
            )
        return False

    def _quit(self) -> None:
        if sys.platform == "win32":
            answer = ctypes.windll.user32.MessageBoxW(
                None, QUIT_TEXT, APP_NAME, _YES_NO_WARNING_TOPMOST
            )
            if answer != _YES:
                return
        self._quitting = True
        self._window.destroy()

    def _watch(self) -> None:
        """Say so when a service stays down: the guard's stops depend on it."""
        pause, bad = threading.Event(), 0
        while not pause.wait(15):
            down = self._room._down()
            bad = bad + 1 if down else 0
            text = f"{APP_NAME}: {', '.join(down)} is down" if down else APP_NAME
            if self._icon.title != text:
                self._icon.title = text
            if bad == 3:
                self._icon.notify(f"Not running: {', '.join(down)}. See Logs.")
