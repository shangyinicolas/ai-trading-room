"""Where the code is, and where this installation keeps its own files."""

import os
from pathlib import Path

HOME_ENV = "AI_TRADER_HOME"
CODE_ROOT = Path(__file__).resolve().parents[1]
"""The repository, or the unpacked files inside the desktop app."""


def project_root() -> Path:
    """The folder with ``config/``, ``.env`` and ``data/``.

    The repository itself, unless ``AI_TRADER_HOME`` names another one: the
    desktop app is installed read-only and keeps these files with the user's.
    """
    home = os.environ.get(HOME_ENV)
    return Path(home) if home else CODE_ROOT
