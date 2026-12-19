"""Versioned SQLite schema migration runner with checksum verification."""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class Migration:
    version: str
    description: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            description TEXT NOT NULL,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )


def apply_migrations(conn: sqlite3.Connection, migrations: Sequence[Migration]) -> list[str]:
    """Apply pending migrations in order. Returns the list of newly applied versions."""
    ensure_migrations_table(conn)
    existing = {
        row[0]: row[1]
        for row in conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
    }

    applied_now: list[str] = []
    for migration in migrations:
        if migration.version in existing:
            if existing[migration.version] != migration.checksum:
                raise RuntimeError(
                    f"Checksum mismatch for migration {migration.version}: "
                    "historical migrations must not be edited."
                )
            continue

        try:
            conn.execute("BEGIN")
            conn.executescript(migration.sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, description, checksum) VALUES (?, ?, ?)",
                (migration.version, migration.description, migration.checksum),
            )
            conn.commit()
            applied_now.append(migration.version)
        except Exception:
            conn.rollback()
            raise

    return applied_now
