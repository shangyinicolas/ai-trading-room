"""The dynamic part of the eligible pool: symbols a daily job found, with an
expiry. The job writes a small JSON file; every process that needs the pool
(backend, broker) reads it, so a symbol the list may hold is also one the
broker may buy. Only the standard library here: this sits under settings.
"""

import json
import logging
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DynamicEntry:
    symbol: str
    sector: str
    """The sector ETF the stock belongs to."""
    kind: str
    """``event`` (a jump on volume) or ``strength`` (relative strength leader)."""
    reason: str
    expires: date


_cache: dict[str, tuple[float, dict[str, DynamicEntry]]] = {}


def _today() -> date:
    return datetime.now(UTC).date()


def load_dynamic(
    path: str, sectors: set[str], today: date | None = None
) -> dict[str, DynamicEntry]:
    """Unexpired entries with a known sector; empty when the file is missing or
    unreadable (the static pool still works)."""
    file = Path(path)
    try:
        mtime = file.stat().st_mtime
    except OSError:
        return {}
    cached = _cache.get(path)
    if cached is None or cached[0] != mtime:
        _cache[path] = (mtime, _read(file))
    day = today or _today()
    return {
        symbol: entry
        for symbol, entry in _cache[path][1].items()
        if entry.expires >= day and entry.sector in sectors
    }


def _read(file: Path) -> dict[str, DynamicEntry]:
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
        entries = {}
        for item in raw["entries"]:
            entry = DynamicEntry(
                symbol=str(item["symbol"]),
                sector=str(item["sector"]),
                kind=str(item["kind"]),
                reason=str(item["reason"]),
                expires=date.fromisoformat(item["expires"]),
            )
            entries[entry.symbol] = entry
        return entries
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("dynamic pool file %s is unreadable; ignoring it", file)
        return {}


def save_dynamic(path: str, entries: list[DynamicEntry], updated: date) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "updated": updated.isoformat(),
        "entries": [{**asdict(e), "expires": e.expires.isoformat()} for e in entries],
    }
    temporary = file.with_suffix(".tmp")
    temporary.write_text(json.dumps(body, ensure_ascii=False, indent=1), "utf-8")
    temporary.replace(file)  # readers never see a half-written file


def updated_on(path: str) -> date | None:
    try:
        return date.fromisoformat(
            json.loads(Path(path).read_text(encoding="utf-8"))["updated"]
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
