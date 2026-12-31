"""Finds and starts moomoo OpenD, which the owner installs and logs in to."""

import os
import subprocess
import sys
from pathlib import Path

OPEND_PORT = 11111


def find_opend() -> Path | None:
    if sys.platform == "win32":
        roots = [os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")]
        places = [
            Path(root) / "moomoo_OpenD" / "moomoo_OpenD.exe" for root in roots if root
        ]
    else:
        places = [
            Path(root) / name
            for root in ("/Applications", Path.home() / "Applications")
            for name in ("moomoo_OpenD.app", "moomoo OpenD.app")
        ]
    return next((place for place in places if place.exists()), None)


def launch_opend() -> bool:
    found = find_opend()
    if found is None:
        return False
    if sys.platform == "win32":
        os.startfile(found)
    else:
        subprocess.Popen(["/usr/bin/open", str(found)])
    return True
