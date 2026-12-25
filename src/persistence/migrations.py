"""Numbered changes of the database, each applied once.

To change the schema, add a migration at the end of the list in database.py:
never edit one that people already applied. A migration only adds tables,
columns or indexes. Before changing a database that exists, a copy is made next
to it, in the "backups" folder; nothing ever deletes these copies.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class MigrationError(RuntimeError):
    """Raised when a database cannot be brought to the version of the code."""


@dataclass(frozen=True)
class Migration:
    """One change. It runs inside a transaction and must not commit."""

    version: int
    name: str
    apply: Callable[[sqlite3.Connection], None]


def migrate(
    connection: sqlite3.Connection, database_path: str, migrations: Sequence[Migration]
) -> list[int]:
    """Apply the missing changes in order, all of them or none."""

    if not _missing(connection, migrations):
        return []
    backup = _back_up(connection, database_path)
    # Two servers may start together: only one applies the changes.
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        missing = _missing(connection, migrations)
        for migration in missing:
            migration.apply(connection)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, datetime.now(UTC).isoformat()),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    if backup is not None and missing:
        logger.warning("Database updated. Its former version is kept in %s", backup)
    return [item.version for item in missing]


def _missing(
    connection: sqlite3.Connection, migrations: Sequence[Migration]
) -> list[Migration]:
    known = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    applied = (
        {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
        if known
        else set()
    )
    unknown = applied - {item.version for item in migrations}
    if unknown:
        raise MigrationError(
            f"This database was updated by a more recent version of the application "
            f"(change {max(unknown)}). Install that version, or restore a copy."
        )
    return [item for item in migrations if item.version not in applied]


def _back_up(connection: sqlite3.Connection, database_path: str) -> Path | None:
    """Copy a database that already holds tables. A new one has nothing to keep."""

    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table'").fetchone():
        return None
    source = Path(database_path)
    folder = source.parent / "backups"
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"{source.stem}-{stamp}.db"
    try:
        folder.mkdir(exist_ok=True)
        copy = sqlite3.connect(target)
        try:
            connection.backup(copy)
            intact = copy.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            copy.close()
    except (OSError, sqlite3.Error) as exc:
        raise MigrationError(f"The database was not changed: its copy failed ({exc}).") from exc
    if intact != "ok":
        raise MigrationError("The database was not changed: its copy is not readable.")
    return target
