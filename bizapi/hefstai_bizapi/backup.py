"""Back up and check the refund-request database. Standard library only, except the app check.

    python -m hefstai_bizapi.backup dump            # consistent copy of BIZAPI_DB_PATH to stdout
    python -m hefstai_bizapi.backup check <file>    # prove a copy can be restored and served

`dump` uses SQLite's online backup API, so the service keeps running and the copy is consistent even in WAL mode
(a plain `cp` of the file can miss pages that are still in the -wal file). The copy is written to a temporary
file, checked with `PRAGMA integrity_check`, then streamed to stdout. infra/backup/backup.sh runs it inside the
container with `docker compose exec`.

`check` opens a copy of a backup, runs the integrity check, counts the refund requests, then starts the API on
the copy (in process, random key, no network) and reads every customer's requests through the API. Both reads
must match. Only counts are printed: the reasons are customer text.
"""
from __future__ import annotations

import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

SQLITE_MAGIC = b"SQLite format 3\x00"


class BackupError(Exception):
    """The database or the backup is not usable."""


def integrity_ok(path: str | Path) -> bool:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        db.close()


def dump(source: str | Path, target: str | Path) -> int:
    """Copy `source` to `target` with the online backup API and check the copy. Returns the number of requests."""
    if not Path(source).is_file():
        raise BackupError(f"{source} not found")
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        # the copy must be a single self-contained file: no -wal file next to it
        dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        dst.close()
        src.close()
    if not integrity_ok(target):
        raise BackupError("integrity check failed on the copy")
    return count_requests(target)


def count_requests(path: str | Path) -> int:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return db.execute("SELECT count(*) FROM refund_requests").fetchone()[0]
    except sqlite3.DatabaseError as e:
        raise BackupError(f"not a refund-request database: {type(e).__name__}") from e
    finally:
        db.close()


def check(backup: str | Path) -> dict:
    """Restore a copy of `backup` into a temporary folder and serve it. Returns counts only."""
    path = Path(backup)
    if not path.is_file():
        raise BackupError(f"{backup} not found")
    with path.open("rb") as f:
        if f.read(len(SQLITE_MAGIC)) != SQLITE_MAGIC:
            raise BackupError("not an SQLite file")
    with tempfile.TemporaryDirectory() as tmp:
        restored = Path(tmp) / "bizapi.sqlite3"
        shutil.copyfile(path, restored)  # never open the backup itself read-write
        if not integrity_ok(restored):
            raise BackupError("integrity check failed")
        rows = count_requests(restored)

        db = sqlite3.connect(restored)
        try:
            expected: dict[str, list[str]] = {}
            for customer_id, invoice_id in db.execute(
                    "SELECT customer_id, invoice_id FROM refund_requests ORDER BY seq"):
                expected.setdefault(customer_id, []).append(invoice_id)
        finally:
            db.close()

        from fastapi.testclient import TestClient  # only needed here; present in the image

        from .app import create_app

        key = secrets.token_urlsafe(24)
        client = TestClient(create_app(key, db_path=str(restored)), headers={"X-API-Key": key})
        served = 0
        for customer_id, invoices in expected.items():
            r = client.get(f"/customers/{customer_id}/refund-requests")
            if r.status_code != 200 or [x["invoice_id"] for x in r.json()] != invoices:
                raise BackupError(f"the API does not serve the restored requests of {customer_id}")
            served += len(invoices)
    return {"refund_requests": rows, "customers": len(expected), "served_by_api": served}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args[:1] == ["dump"] and len(args) == 1:
            source = os.environ.get("BIZAPI_DB_PATH", "")
            if not source or source == ":memory:":
                raise BackupError("BIZAPI_DB_PATH is not set to a file")
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "copy.sqlite3"
                rows = dump(source, target)
                with target.open("rb") as f:
                    shutil.copyfileobj(f, sys.stdout.buffer)
            print(f"bizapi: {rows} refund requests", file=sys.stderr)
            return 0
        if args[:1] == ["check"] and len(args) == 2:
            result = check(args[1])
            print(f"restored bizapi: {result['refund_requests']} refund requests for {result['customers']} customers, "
                  f"{result['served_by_api']} served by the API")
            return 0
    except BackupError as e:
        print(f"bizapi backup: {e}", file=sys.stderr)
        return 1
    print("usage: python -m hefstai_bizapi.backup dump | check <file>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
