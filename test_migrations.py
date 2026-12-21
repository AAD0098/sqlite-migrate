import sqlite3
import unittest
from unittest.mock import patch

from migrations import Migration, apply_migrations, pending_migrations


INITIAL = [
    Migration("001", "create users table", "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE);"),
    Migration("002", "create notes table", "CREATE TABLE notes (id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT NOT NULL);"),
]


class TestMigrations(unittest.TestCase):
    def test_invalid_lists_are_rejected_before_any_sql(self):
        cases = [
            (INITIAL + [INITIAL[0]], "Duplicate migration 001"),
            (INITIAL[::-1], "Out of order migration 001 after 002"),
            (INITIAL + [Migration("003", "empty", "")], "Empty SQL for migration 003"),
            (INITIAL + [Migration("003", "blank", " \n\t")], "Empty SQL for migration 003"),
        ]
        for operation in (pending_migrations, apply_migrations):
            for scripts, message in cases:
                with self.subTest(operation=operation.__name__, message=message):
                    conn = sqlite3.connect(":memory:")
                    self.addCleanup(conn.close)
                    statements = []
                    conn.set_trace_callback(statements.append)
                    with self.assertRaisesRegex(ValueError, message):
                        operation(conn, scripts)
                    self.assertEqual(statements, [])

    def test_apply_is_idempotent(self):
        conn = sqlite3.connect(":memory:")
        self.assertEqual(apply_migrations(conn, INITIAL), ["001", "002"])
        self.assertEqual(apply_migrations(conn, INITIAL), [])
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertTrue({"schema_migrations", "users", "notes"}.issubset(tables))

    def test_duration_is_measured_per_script_and_preserved_on_rerun(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        with patch("migrations.perf_counter_ns", side_effect=[0, 250_000, 9_000_000, 21_500_000]):
            apply_migrations(conn, INITIAL)
            self.assertEqual(apply_migrations(conn, INITIAL), [])
        rows = conn.execute("SELECT version, duration_ms FROM schema_migrations ORDER BY version")
        self.assertEqual(rows.fetchall(), [("001", 0.25), ("002", 12.5)])

    def test_legacy_history_is_upgraded_only_on_apply(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("""CREATE TABLE schema_migrations (
            version TEXT PRIMARY KEY, description TEXT NOT NULL, checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        first = INITIAL[0]
        conn.execute(first.sql)
        conn.execute(
            "INSERT INTO schema_migrations (version, description, checksum) VALUES (?, ?, ?)",
            (first.version, first.description, first.checksum),
        )
        conn.commit()
        self.assertEqual(pending_migrations(conn, INITIAL), INITIAL[1:])
        self.assertEqual(len(conn.execute("PRAGMA table_info(schema_migrations)").fetchall()), 4)
        with patch("migrations.perf_counter_ns", return_value=100):
            self.assertEqual(apply_migrations(conn, INITIAL), ["002"])
        rows = conn.execute("SELECT version, duration_ms FROM schema_migrations ORDER BY version")
        self.assertEqual(rows.fetchall(), [("001", None), ("002", 0.0)])

    def test_checksum_mismatch_raises(self):
        conn = sqlite3.connect(":memory:")
        apply_migrations(conn, INITIAL)
        tampered = [
            Migration("001", "create users table", "CREATE TABLE users (id INTEGER PRIMARY KEY);"),
        ]
        with self.assertRaises(RuntimeError):
            apply_migrations(conn, tampered)

    def test_failed_migration_is_not_recorded(self):
        conn = sqlite3.connect(":memory:")
        bad = [
            INITIAL[0],
            Migration("002", "broken sql", "THIS IS NOT VALID SQL;"),
        ]
        with self.assertRaises(sqlite3.OperationalError):
            apply_migrations(conn, bad)
        recorded = conn.execute("SELECT version, duration_ms FROM schema_migrations").fetchall()
        self.assertEqual([row[0] for row in recorded], ["001"])
        self.assertGreaterEqual(recorded[0][1], 0)


if __name__ == "__main__":
    unittest.main()
