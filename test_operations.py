import sqlite3
from io import StringIO
from batch import import_csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from batch import import_rows
from migrations import Migration, apply_migrations


class Operations(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "db.sqlite"
        self.conn = sqlite3.connect(self.db)
        self.addCleanup(self.conn.close)

    def test_bulk(self):
        self.conn.execute("CREATE TABLE data(id INTEGER PRIMARY KEY)")
        for dry in (True, False):
            report = import_rows(
                self.conn,
                "INSERT INTO data VALUES (?)",
                ["1", "bad", "1", "2"],
                lambda r: (int(r),),
                dry_run=dry,
            )
            self.assertEqual(report["succeeded"], 2)
            self.assertEqual([e["row"] for e in report["errors"]], [2, 3])
            self.assertEqual(
                self.conn.execute("SELECT count(*) FROM data").fetchone()[0], 0 if dry else 2
            )

    def test_lock_and_rollback(self):
        apply_migrations(self.conn, [])
        self.conn.execute("INSERT INTO migration_lock(id, owner) VALUES (1, 'other')")
        self.conn.commit()
        with self.assertRaisesRegex(RuntimeError, "locked"):
            apply_migrations(self.conn, [])
        self.conn.execute("DELETE FROM migration_lock")
        self.conn.commit()
        with self.assertRaises(sqlite3.Error):
            apply_migrations(self.conn, [Migration("1", "bad", "CREATE TABLE x(id); BAD SQL;")])
        self.assertIsNone(self.conn.execute("SELECT * FROM migration_lock").fetchone())
        self.conn.execute("CREATE TABLE x(id)")

    def test_cli(self):
        def run(command, *flags):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("cli.py")),
                    command,
                    str(self.db),
                    str(self.root),
                    *flags,
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

        file = self.root / "001.sql"
        file.write_text("CREATE TABLE a(id);")
        self.assertIn("001 pending", run("apply", "--dry-run").stdout)
        self.assertIn("001 pending", run("status").stdout)
        self.assertEqual(run("apply").returncode, 0)
        self.assertIn("001 applied", run("status").stdout)
        file.write_text("SELECT 1;")
        self.assertIn("Checksum mismatch", run("status").stderr)
        self.assertNotEqual(run("apply").returncode, 0)
        file.write_text("CREATE TABLE a(id);")
        (self.root / "002.sql").write_text("BAD SQL;")
        self.assertNotEqual(run("apply").returncode, 0)

    def test_streaming(self):
        self.conn.execute("CREATE TABLE rows(n INTEGER UNIQUE)")
        errors = []
        stream = StringIO("n\n1\n2\nbad\n2\n3\n")
        result = import_csv(
            self.conn,
            "INSERT INTO rows VALUES (?)",
            stream,
            lambda row: (int(row["n"]),),
            chunk_size=2,
            max_error_rate=0.4,
            on_error=errors.append,
        )
        self.assertTrue(result["aborted"])
        self.assertEqual([e["row"] for e in errors], [3, 4])
        self.assertEqual(result["succeeded"], 2)
        self.assertEqual(stream.read().strip(), "3")

    def test_verify_and_preview(self):
        def run(*args):
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).with_name("cli.py")),
                    args[0],
                    str(self.db),
                    str(self.root),
                    *args[1:],
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )

        a, b = self.root / "a.sql", self.root / "b.sql"
        a.write_text("CREATE TABLE sample(id);")
        b.write_text("SELECT 1;")
        self.assertIn("CREATE TABLE sample", run("apply", "--dry-run").stdout)
        self.assertEqual(run("apply").returncode, 0)
        self.assertEqual(run("verify").returncode, 0)
        a.write_text("SELECT 2;")
        b.unlink()
        report = run("verify")
        self.assertEqual(report.returncode, 1)
        self.assertIn("Checksum mismatch for migration a", report.stderr)
        self.assertIn("Missing migration b", report.stderr)
