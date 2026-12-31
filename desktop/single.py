"""One running copy per user: a second launch brings the first to the front."""

import sys
import threading
from collections.abc import Callable
from pathlib import Path


class SingleInstance:
    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._show = folder / "show-window"
        self._file = (folder / "app.lock").open("a+b")

    def acquire(self) -> bool:
        """True for the first copy. The lock ends with the process."""
        try:
            if sys.platform == "win32":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._show.touch()
            return False
        self._show.unlink(missing_ok=True)
        return True

    def watch(self, show: Callable[[], None]) -> None:
        def loop() -> None:
            pause = threading.Event()
            while not pause.wait(1):
                if self._show.exists():
                    self._show.unlink(missing_ok=True)
                    show()

        threading.Thread(target=loop, daemon=True).start()
