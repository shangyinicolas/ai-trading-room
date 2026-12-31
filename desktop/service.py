"""Runs one background service of the desktop app.

The installed app has no Python of its own to call, so this program stands in:
``<service program> -m backend`` works like ``python -m backend``, for the
services listed here only.
"""

import contextlib
import os
import runpy
import signal
import sys
import threading
import time
from pathlib import Path

MODULES = ("backend", "guard", "mcp_servers.broker", "mcp_servers.data")
STOP_FILE_ENV = "AI_TRADER_STOP_FILE"
APP_PID_ENV = "AI_TRADER_APP_PID"
_GRACE_S = 10.0


class AppWatch:
    """Whether the app that started this service is still running."""

    def __init__(self, pid: int) -> None:
        self._pid = pid
        self._handle: int | None = None
        if sys.platform == "win32":
            import ctypes

            synchronize = 0x00100000
            open_process = ctypes.windll.kernel32.OpenProcess
            open_process.restype = ctypes.c_void_p
            self._handle = open_process(synchronize, False, pid)

    def gone(self) -> bool:
        if sys.platform == "win32":
            import ctypes

            if self._handle is None:
                return True
            wait = ctypes.windll.kernel32.WaitForSingleObject
            wait.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
            return wait(self._handle, 0) == 0
        try:
            os.kill(self._pid, 0)
        except ProcessLookupError:
            return True
        return False


def _stop_when_asked(stop_file: Path, app_pid: int) -> None:
    """End this service when the app asks it to, or when the app is gone."""
    app = AppWatch(app_pid)
    while not (stop_file.exists() or app.gone()):
        time.sleep(0.5)
    if sys.platform == "win32":
        signal.raise_signal(signal.SIGINT)
    else:
        # Raised in this thread it would not wake the main one, which waits in
        # the event loop.
        main_thread = threading.main_thread().ident
        assert main_thread is not None
        signal.pthread_kill(main_thread, signal.SIGINT)
    time.sleep(_GRACE_S)
    os._exit(1)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 2 or args[0] != "-m" or args[1] not in MODULES:
        raise SystemExit(f"usage: -m <{' | '.join(MODULES)}> [arguments]")
    module, rest = args[1], args[2:]
    # Data servers are children of the services: they end with their pipe.
    stop_file = os.environ.get(STOP_FILE_ENV)
    if stop_file and module != "mcp_servers.data":
        threading.Thread(
            target=_stop_when_asked,
            args=(Path(stop_file), int(os.environ[APP_PID_ENV])),
            daemon=True,
        ).start()
    sys.argv = [module, *rest]
    with contextlib.suppress(KeyboardInterrupt):
        runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
