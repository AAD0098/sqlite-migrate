"""Bulk import into an existing table using a caller-supplied INSERT."""

import csv
from itertools import islice
import sqlite3
from uuid import uuid4


def import_rows(conn, insert_sql, rows, validate, *, dry_run=False):
    """validate(row) returns bind parameters or raises ValueError. Never commit an outer transaction."""
    errors = []
    total = 0
    batch = "batch_" + uuid4().hex
    conn.execute(f"SAVEPOINT {batch}")
    try:
        for total, row in enumerate(rows, 1):
            conn.execute("SAVEPOINT current_row")
            try:
                conn.execute(insert_sql, validate(row))
            except (ValueError, sqlite3.IntegrityError, sqlite3.DataError) as exc:
                conn.execute("ROLLBACK TO current_row")
                errors.append({"row": total, "error": str(exc)})
            finally:
                conn.execute("RELEASE current_row")
        if dry_run:
            conn.execute(f"ROLLBACK TO {batch}")
    except BaseException:
        conn.execute(f"ROLLBACK TO {batch}")
        raise
    finally:
        conn.execute(f"RELEASE {batch}")
    return {
        "total": total,
        "succeeded": total - len(errors),
        "failed": len(errors),
        "errors": errors,
    }


def import_csv(
    conn, insert_sql, stream, validate, *, chunk_size=500, max_error_rate=None, on_error=None
):
    """Stream an open CSV with headers. Stop after a chunk exceeds the cumulative failure rate.

    Completed chunks remain imported. on_error receives each error with a one-based
    data row number. Stream errors to a sink to avoid accumulating them in memory.
    """
    if type(chunk_size) is not int or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    if max_error_rate is not None and not 0 <= max_error_rate <= 1:
        raise ValueError("max_error_rate must be between zero and one")
    reader = csv.DictReader(stream)
    summary = dict(total=0, succeeded=0, failed=0, aborted=False)
    while True:
        result = import_rows(conn, insert_sql, islice(reader, chunk_size), validate)
        if not result["total"]:
            return summary
        if on_error is not None:
            for error in result["errors"]:
                on_error({**error, "row": summary["total"] + error["row"]})
        for key in ("total", "succeeded", "failed"):
            summary[key] += result[key]
        if max_error_rate is not None and summary["failed"] / summary["total"] > max_error_rate:
            summary["aborted"] = True
            return summary
