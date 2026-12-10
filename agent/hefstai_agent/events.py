"""Support events (Lab 9): one row per handled message and per SLA alert, in SQLite. Never customer text.

The table is the source of the operations dashboard, the Voice of Customer report and the cost report
(analytics/). Privacy works the same way as the traces (tracing.py): a row is built only from an allowlist of
columns, every string must be a short enum (ids, labels, article ids), and anything else is dropped. The
message text, the reply, the draft, the note and customer data never reach this module's output.

Writing an event never reaches the customer flow: every error is swallowed and only its type is logged.

    python -m hefstai_agent.events dump            # consistent copy of EVENTS_DB_PATH to stdout (backup.sh)
    python -m hefstai_agent.events check <file>    # integrity check and row counts of a copy
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("hefstai_agent")

KINDS = ("message", "sla_warning", "sla_breach")
PLANS = ("free", "starter", "pro", "business")
TRIAGE_COLUMNS = ("team", "category", "intent", "urgency", "sentiment", "language")
TEXT_COLUMNS = ("kind", "action", "reason", "plan", "fallback", "cited", *TRIAGE_COLUMNS)
INT_COLUMNS = ("conversation_id", "message_id", "sla_risk", "handed_off", "input_tokens", "output_tokens", "ms")
COLUMNS = ("ts", *TEXT_COLUMNS, *INT_COLUMNS, "cost_usd")
_ENUM = re.compile(r"^[a-z0-9_.:\-]{1,64}$")
_ARTICLE = re.compile(r"^[a-z0-9\-]{1,64}$")
SQLITE_MAGIC = b"SQLite format 3\x00"
INSERT = (
    "INSERT INTO events (ts, kind, action, reason, plan, fallback, cited, team, category, intent, urgency, sentiment, "
    "language, conversation_id, message_id, sla_risk, handed_off, input_tokens, output_tokens, ms, cost_usd) "
    "VALUES (:ts, :kind, :action, :reason, :plan, :fallback, :cited, :team, :category, :intent, :urgency, :sentiment, "
    ":language, :conversation_id, :message_id, :sla_risk, :handed_off, :input_tokens, :output_tokens, :ms, :cost_usd)"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,              -- UTC, ISO 8601
    kind TEXT NOT NULL,            -- message | sla_warning | sla_breach
    conversation_id INTEGER NOT NULL,
    message_id INTEGER,
    action TEXT,                   -- answer | escalate
    reason TEXT,                   -- answered, human_requested, refund_request, ...
    team TEXT, category TEXT, intent TEXT, urgency TEXT, sentiment TEXT, language TEXT,
    plan TEXT,                     -- free | starter | pro | business, only for a verified customer
    sla_risk INTEGER,
    handed_off INTEGER,
    fallback TEXT,
    cited TEXT,                    -- article ids, comma-separated
    input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL, ms INTEGER
);
CREATE INDEX IF NOT EXISTS events_ts ON events (ts);
CREATE INDEX IF NOT EXISTS events_conversation ON events (conversation_id, kind);
"""

TOKEN_KEYS = {"input_tokens": ("input_tokens", "triage_input_tokens", "verifier_input_tokens"),
              "output_tokens": ("output_tokens", "triage_output_tokens", "verifier_output_tokens")}
COST_KEYS = ("cost_usd", "triage_cost_usd", "verifier_cost_usd")


def _enum(value) -> str | None:
    return value if isinstance(value, str) and _ENUM.fullmatch(value) else None


def _int(value) -> int | None:
    if isinstance(value, bool):
        return int(value)
    return value if isinstance(value, int) else None


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sanitize(row: dict) -> dict:
    """The allowlisted, enum-or-number view of a row. Unknown keys and free text are dropped."""
    out: dict = {}
    for key in TEXT_COLUMNS:
        if key == "cited":
            ids = row.get("cited")
            kept = [a for a in ids if isinstance(a, str) and _ARTICLE.fullmatch(a)] if isinstance(ids, (list, tuple)) else []
            out["cited"] = ",".join(dict.fromkeys(kept)) or None
            continue
        out[key] = _enum(row.get(key))
    if out.get("kind") not in KINDS:
        raise ValueError("unknown event kind")
    if out.get("plan") not in PLANS:
        out["plan"] = None
    for key in INT_COLUMNS:
        out[key] = _int(row.get(key))
    if out["conversation_id"] is None:
        raise ValueError("conversation_id is required")
    cost = row.get("cost_usd")
    out["cost_usd"] = round(float(cost), 6) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None
    ts = row.get("ts")
    out["ts"] = ts if isinstance(ts, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", ts) else now_iso()
    return out


def message_event(info: dict, language: str | None = None) -> dict:
    """Build the row of one handled message from the per-message info dict (service.py)."""
    triage = info.get("triage") if isinstance(info.get("triage"), dict) else {}
    row = {k: triage.get(k) for k in TRIAGE_COLUMNS}
    if not row.get("language"):
        row["language"] = language
    escalated = info.get("action") == "escalate"
    row.update(
        kind="message", conversation_id=info.get("conversation"), message_id=info.get("message"),
        action=info.get("action"), reason=info.get("reason"), plan=info.get("plan"), cited=info.get("cited"),
        fallback=info.get("fallback"), sla_risk=bool(info.get("sla_risk")),
        handed_off=escalated or bool(info.get("sla_handoff")) or bool(info.get("fallback")), ms=info.get("ms"),
    )
    for column, keys in TOKEN_KEYS.items():
        values = [info[k] for k in keys if isinstance(info.get(k), int)]
        row[column] = sum(values) if values else None
    costs = [info[k] for k in COST_KEYS if isinstance(info.get(k), (int, float))]
    row["cost_usd"] = sum(costs) if costs else None
    return row


def connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5.0)
    db.execute("PRAGMA journal_mode=WAL")  # the agent and the SLA checker write; the dashboard reads
    db.executescript(SCHEMA)
    return db


class EventStore:
    """Appends events to an SQLite file. record() never raises."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        connect(self.path).close()  # create the file and schema at start, so a bad path fails fast

    def record(self, row: dict) -> bool:
        try:
            clean = sanitize(row)
            db = connect(self.path)
            try:
                with db:
                    db.execute(INSERT, clean)
            finally:
                db.close()
            return True
        except Exception as e:  # a lost event must never stop a reply
            log.warning(json.dumps({"event_error": type(e).__name__}))
            return False

    def has(self, conversation_id: int, kind: str) -> bool:
        """True when this conversation already has an event of this kind (the SLA checker alerts once)."""
        try:
            db = connect(self.path)
            try:
                return db.execute("SELECT 1 FROM events WHERE conversation_id = ? AND kind = ? LIMIT 1",
                                  (conversation_id, kind)).fetchone() is not None
            finally:
                db.close()
        except sqlite3.Error:
            return False


class NullEventStore:
    def record(self, row: dict) -> bool:
        return False

    def has(self, conversation_id: int, kind: str) -> bool:
        return False


def build_event_store(path: str):
    return EventStore(path) if path else NullEventStore()


# --- backup -------------------------------------------------------------------------------------------------

class BackupError(Exception):
    """The events database or its copy is not usable."""


def counts(path: str | Path) -> dict[str, int]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("integrity check failed")
        return dict(db.execute("SELECT kind, count(*) FROM events GROUP BY kind ORDER BY kind").fetchall())
    except sqlite3.DatabaseError as e:
        raise BackupError(f"not an events database: {type(e).__name__}") from e
    finally:
        db.close()


def dump(source: str | Path, target: str | Path) -> dict[str, int]:
    """Copy `source` to `target` with SQLite's online backup API (consistent in WAL mode) and check the copy."""
    if not Path(source).is_file():
        raise BackupError(f"{source} not found")
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
    finally:
        dst.close()
        src.close()
    return counts(target)


def check(backup: str | Path) -> dict[str, int]:
    path = Path(backup)
    if not path.is_file():
        raise BackupError(f"{backup} not found")
    with path.open("rb") as f:
        if f.read(len(SQLITE_MAGIC)) != SQLITE_MAGIC:
            raise BackupError("not an SQLite file")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "events.sqlite3"
        shutil.copyfile(path, copy)  # never open the backup itself
        return counts(copy)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args == ["dump"]:
            source = os.environ.get("EVENTS_DB_PATH", "")
            if not source:
                raise BackupError("EVENTS_DB_PATH is not set")
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "copy.sqlite3"
                n = dump(source, target)
                with target.open("rb") as f:
                    shutil.copyfileobj(f, sys.stdout.buffer)
            print(f"events: {sum(n.values())} rows", file=sys.stderr)
            return 0
        if args[:1] == ["check"] and len(args) == 2:
            n = check(args[1])
            print("restored events: " + (", ".join(f"{k} {v}" for k, v in n.items()) or "no rows"))
            return 0
    except BackupError as e:
        print(f"events backup: {e}", file=sys.stderr)
        return 1
    print("usage: python -m hefstai_agent.events dump | check <file>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
