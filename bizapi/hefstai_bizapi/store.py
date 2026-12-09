"""Refund requests in SQLite, so they survive a restart. Standard library only.

One connection guarded by a lock: the service runs one process, and FastAPI runs sync routes in a thread pool.
The customers, invoices and incidents stay synthetic seed data in data.py; only what the API creates is stored.

A person's decision (Lab 8) is a row in a second table, never an update of the request: the request keeps the
status it was created with in the database, the API shows the decision on top of it, and a request is decided
once. The new table is created next to the old one, so an existing database needs no migration.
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
DECISIONS = """
CREATE TABLE IF NOT EXISTS refund_decisions (
    request_seq INTEGER PRIMARY KEY REFERENCES refund_requests(seq),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'denied')),
    decided_by TEXT NOT NULL,
    note TEXT NOT NULL,
    decided TEXT NOT NULL
)
"""
SELECT = ("SELECT r.*, d.decision, d.decided_by, d.note, d.decided FROM refund_requests r "
          "LEFT JOIN refund_decisions d ON d.request_seq = r.seq")


class AlreadyRequested(Exception):
    """A refund request already exists for this invoice."""


class AlreadyDecided(Exception):
    """A person already decided this refund request."""


class UnknownRequest(Exception):
    """No refund request with this id."""


class RefundStore:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            if path != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(SCHEMA)
            self._db.execute(DECISIONS)

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        out = {
            "id": f"ref_{r['seq']:04d}", "customer_id": r["customer_id"], "invoice_id": r["invoice_id"],
            "amount_eur": r["amount_eur"], "reason": r["reason"], "status": r["decision"] or r["status"],
            "requires_human_approval": True, "high_value": bool(r["high_value"]), "created": r["created"],
        }
        if r["decision"]:
            out["decision"] = {"by": r["decided_by"], "note": r["note"], "at": r["decided"]}
        return out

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
            row = self._db.execute(SELECT + " WHERE r.seq = ?", (cur.lastrowid,)).fetchone()
        return self._row(row)

    def for_customer(self, customer_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(SELECT + " WHERE r.customer_id = ? ORDER BY r.seq", (customer_id,)).fetchall()
        return [self._row(r) for r in rows]

    def pending(self) -> list[dict]:
        """The queue a person works: every request without a decision, oldest first."""
        with self._lock:
            rows = self._db.execute(SELECT + " WHERE d.decision IS NULL ORDER BY r.seq").fetchall()
        return [self._row(r) for r in rows]

    def decide(self, request_id: str, decision: str, decided_by: str, note: str, decided: str) -> dict:
        """Record a person's decision once. Raises UnknownRequest or AlreadyDecided."""
        seq = int(request_id.removeprefix("ref_"))
        with self._lock:
            if self._db.execute("SELECT 1 FROM refund_requests WHERE seq = ?", (seq,)).fetchone() is None:
                raise UnknownRequest(request_id)
            try:
                self._db.execute(
                    "INSERT INTO refund_decisions (request_seq, decision, decided_by, note, decided) VALUES (?, ?, ?, ?, ?)",
                    (seq, decision, decided_by, note, decided))
            except sqlite3.IntegrityError as e:
                raise AlreadyDecided(request_id) from e
            row = self._db.execute(SELECT + " WHERE r.seq = ?", (seq,)).fetchone()
        return self._row(row)

    def close(self) -> None:
        with self._lock:
            self._db.close()
