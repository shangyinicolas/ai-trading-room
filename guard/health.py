"""Liveness of the guard loop, for the container healthcheck.

The loop touches a file every round; ``python -m guard.health`` exits 0 when
the file is recent and 1 otherwise. The file is local to the process (the
temp directory), never in the data volume; the desktop app, which has no
container, keeps it with its own data.
"""

import os
import sys
import tempfile
import time
from pathlib import Path

from core.paths import HOME_ENV, project_root

HEARTBEAT = (
    # Two installations on one computer must not vouch for each other's guard.
    project_root() / "data" / "guard-heartbeat"
    if os.environ.get(HOME_ENV)
    else Path(tempfile.gettempdir()) / "ai-trader-guard-heartbeat"
)
MAX_AGE_S = 120.0
"""Several ticks plus a slow reconnect attempt; the loop must stall to exceed it."""


def beat(path: Path = HEARTBEAT) -> None:
    path.touch()


def healthy(path: Path = HEARTBEAT, max_age_s: float = MAX_AGE_S) -> bool:
    try:
        return time.time() - path.stat().st_mtime <= max_age_s
    except OSError:
        return False


if __name__ == "__main__":
    sys.exit(0 if healthy() else 1)
