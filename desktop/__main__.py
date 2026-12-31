"""Start the desktop app: ``uv run --group desktop python -m desktop``."""

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import webview

from desktop.app import Room, open_window
from desktop.home import app_dir
from desktop.single import SingleInstance


def main() -> int:
    folder = app_dir()
    folder.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            RotatingFileHandler(
                folder / "app.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8"
            )
        ],
    )
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":
        from desktop.selftest import run

        return run(Path(sys.argv[2]))
    instance = SingleInstance(folder)
    if not instance.acquire():
        return 0
    room = Room()
    window = open_window(room)
    tray = None
    if sys.platform == "win32":
        from desktop.tray import Tray

        icon = Path(__file__).parent / "icons" / "icon.png"
        tray = Tray(room, window, str(icon))
        tray.start()

    def show() -> None:
        window.show()
        window.restore()

    instance.watch(show)
    try:
        webview.start(
            room._resume, gui="edgechromium" if sys.platform == "win32" else None
        )
    finally:
        room._stop()
        if tray is not None:
            tray.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
