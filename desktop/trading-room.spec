# PyInstaller build of the desktop app, for Windows and macOS:
#   uv run --group desktop pyinstaller --noconfirm desktop/trading-room.spec
# Build the web page first (npm --prefix web run build).
import sys
import tomllib
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
NAME = "AI Trading Room"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
ICON = str(ROOT / "desktop" / "icons" / "icon.png")

# Our own packages, all of them: the services are started by module name.
OURS = [
    "backend", "core", "desktop", "guard", "mcp_servers", "meeting", "newswatch",
    "notify", "reflection", "scheduler", "sizing", "strategylab", "trackrecord",
    "universe",
]
sys.path.insert(0, str(ROOT))
hidden = [module for package in OURS for module in collect_submodules(package)]
datas = [
    (str(ROOT / "prompts"), "prompts"),
    (str(ROOT / "skills"), "skills"),
    (str(ROOT / "web" / "dist"), "web/dist"),
    (str(ROOT / "desktop" / "page"), "desktop/page"),
    (ICON, "desktop/icons"),
    (str(ROOT / ".env.example"), "."),
    (str(ROOT / "LICENSE"), "."),
    (str(ROOT / "NOTICE"), "."),
]
# Only the examples: config/local holds the builder's own settings.
datas += [(str(p), "config") for p in (ROOT / "config").glob("*.example.yaml")]
for package in OURS:
    for path in (ROOT / package).rglob("*"):
        if path.suffix in {".sql", ".json", ".md", ".tradermonty"} and path.is_file():
            datas.append((str(path), str(path.parent.relative_to(ROOT))))
binaries = []
# Packages that load their own files or modules by name at run time.
for package in ("moomoo", "exchange_calendars", "pandas_market_calendars", "yfinance"):
    more_datas, more_binaries, more_hidden = collect_all(package)
    datas += more_datas
    binaries += more_binaries
    hidden += more_hidden
for package in ("mcp", "langgraph", "langgraph-checkpoint-sqlite", "anthropic", "openai"):
    datas += copy_metadata(package)


# One analysis for both programs: they share nearly everything.
found = Analysis(
    [str(ROOT / "desktop" / "__main__.py"), str(ROOT / "desktop" / "service.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "IPython", "PyQt5", "PySide6"],
)
code = PYZ(found.pure)


def program(name, script, console):
    other = {"__main__": "service", "service": "__main__"}[script]
    return EXE(
        code,
        [entry for entry in found.scripts if entry[0] != other],
        exclude_binaries=True,
        name=name,
        console=console,
        icon=ICON,
    )


# The services need real standard input and output, so theirs is a console
# program; the app starts it without a window.
folder = COLLECT(
    program(NAME, "__main__", console=False),
    program("trading-room-service", "service", console=True),
    found.binaries,
    found.datas,
    name=NAME,
)

if sys.platform == "darwin":
    BUNDLE(
        folder,
        name=f"{NAME}.app",
        icon=ICON,
        bundle_identifier="io.github.shangyinicolas.ai-trading-room",
        version=VERSION,
        info_plist={
            "NSHighResolutionCapable": True,
            # What the libraries inside ask for; desktop.yml prints it.
            "LSMinimumSystemVersion": "15.0",
            # The guard's checks must go on while the window is in the background.
            "NSAppSleepDisabled": True,
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "LSApplicationCategoryType": "public.app-category.finance",
        },
    )
