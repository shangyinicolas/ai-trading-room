"""Shared SQLite setup: WAL mode and numbered migration scripts."""

import asyncio
from pathlib import Path

import aiosqlite


def _read_scripts(migrations_dir: Path) -> list[tuple[str, str]]:
    return [
        (script.stem, script.read_text(encoding="utf-8"))
        for script in sorted(migrations_dir.glob("*.sql"))
    ]


async def open_database(path: Path, migrations_dir: Path) -> aiosqlite.Connection:
    """Open ``path`` (creating it), enable WAL and apply pending migrations.

    Migrations are ``*.sql`` files applied in name order, each in its own
    transaction, and recorded in ``schema_migrations``.
    """
    await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
    db = await aiosqlite.connect(path)
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")
    await db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)"
    )
    async with db.execute("SELECT version FROM schema_migrations") as cursor:
        applied = {row[0] for row in await cursor.fetchall()}
    for version, sql in await asyncio.to_thread(_read_scripts, migrations_dir):
        if version in applied:
            continue
        await db.executescript(
            "BEGIN;\n"
            + sql
            + f"\nINSERT INTO schema_migrations (version) VALUES ('{version}');"
            + "\nCOMMIT;"
        )
    return db
