import sqlite3
import unittest

from migrations import Migration, apply_migrations


INITIAL = [
    Migration("001", "create users table", "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE);"),
    Migration("002", "create notes table", "CREATE TABLE notes (id INTEGER PRIMARY KEY, user_id INTEGER, body TEXT NOT NULL);"),
]


class TestMigrations(unittest.TestCase):
    def test_apply_is_idempotent(self):
        conn = sqlite3.connect(":memory:")
        self.assertEqual(apply_migrations(conn, INITIAL), ["001", "002"])
        self.assertEqual(apply_migrations(conn, INITIAL), [])
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertTrue({"schema_migrations", "users", "notes"}.issubset(tables))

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
        recorded = [r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()]
        self.assertEqual(recorded, ["001"])


if __name__ == "__main__":
    unittest.main()
