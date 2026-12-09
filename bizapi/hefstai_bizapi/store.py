"""Refund requests in SQLite, so they survive a restart. Standard library only.

One connection guarded by a lock: the service runs one process, and FastAPI runs sync routes in a thread pool.
The customers, invoices and incidents stay synthetic seed data in data.py; only what the API creates is stored.
"""
from __future__ import annotations

import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS refund_requests (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id TEXT NOT NULL,
    invoice_id TEXT NOT NULL UNIQUE,
    amount_eur REAL NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status = 'pending_approval'),
    high_value INTEGER NOT NULL,
    created TEXT NOT NULL
)
"""


class AlreadyRequested(Exception):
    """A refund request already exists for this invoice."""


class RefundStore:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(SCHEMA)

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        return {
            "id": f"ref_{r['seq']:04d}", "customer_id": r["customer_id"], "invoice_id": r["invoice_id"],
            "amount_eur": r["amount_eur"], "reason": r["reason"], "status": r["status"],
            "requires_human_approval": True, "high_value": bool(r["high_value"]), "created": r["created"],
        }

    def create(self, customer_id: str, invoice_id: str, amount_eur: float, reason: str, high_value: bool,
               created: str) -> dict:
        """Insert a request with status pending_approval. Raises AlreadyRequested for a second one on the invoice."""
        with self._lock:
            try:
                cur = self._db.execute(
                    "INSERT INTO refund_requests (customer_id, invoice_id, amount_eur, reason, status, high_value, created)"
                    " VALUES (?, ?, ?, ?, 'pending_approval', ?, ?)",
                    (customer_id, invoice_id, amount_eur, reason, int(high_value), created))
            except sqlite3.IntegrityError as e:
                raise AlreadyRequested(invoice_id) from e
            row = self._db.execute("SELECT * FROM refund_requests WHERE seq = ?", (cur.lastrowid,)).fetchone()
        return self._row(row)

    def for_customer(self, customer_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM refund_requests WHERE customer_id = ? ORDER BY seq", (customer_id,)).fetchall()
        return [self._row(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()
