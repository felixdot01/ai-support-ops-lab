"""Operational KPIs from the events table. Standard library only; one function, `compute`, feeds the dashboard,
the Voice of Customer report and the cost report, so the three always show the same numbers.

Definitions (per conversation, the unit a customer experiences):
- AI resolution: at least one bot answer and never handed to a person.
- Hand-off: any message escalated, or answered but sent to people (SLA risk, failed delivery).
- Bot first response: the handling time (ms) of the conversation's first message, from webhook to reply.
- SLA compliance: share of handed-off conversations without an sla_breach event. Human reply times are not in
  the events table, so this is the only human-side number (see the lab doc's limitations).
- Estimated CSAT: NOT a survey. A conversation counts as satisfied when it was resolved by the AI or handed off
  without an SLA breach, and its sentiment was not negative. It is a proxy and is always labelled as one.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from pathlib import Path

GAP_REASONS = ("low_confidence", "not_grounded", "not_verified")  # the help center did not cover the question


def load(path: str | Path) -> tuple[list[dict], str]:
    """All event rows, oldest first, and the data source ("synthetic ..." or "production")."""
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in db.execute("SELECT * FROM events ORDER BY ts, id")]
        has_meta = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'dataset'").fetchone()
        source = db.execute("SELECT source FROM dataset LIMIT 1").fetchone()[0] if has_meta else "production"
    finally:
        db.close()
    return rows, source


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * p // 100))  # ceil
    return ordered[int(rank) - 1]


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def conversations(rows: list[dict]) -> dict[int, dict]:
    """One summary per conversation, from its message rows and SLA events."""
    convs: dict[int, dict] = {}
    for r in rows:
        c = convs.setdefault(r["conversation_id"], {
            "id": r["conversation_id"], "start": None, "messages": 0, "answered": False, "handed_off": False,
            "category": None, "intent": None, "sentiment": None, "team": None, "language": None, "plan": None,
            "first_ms": None, "cost_usd": 0.0, "warning": False, "breach": False, "reasons": [],
        })
        if r["kind"] == "sla_warning":
            c["warning"] = True
        elif r["kind"] == "sla_breach":
            c["breach"] = True
        if r["kind"] != "message":
            c["plan"] = c["plan"] or r.get("plan")
            continue
        c["messages"] += 1
        if c["start"] is None:
            c["start"], c["first_ms"] = r["ts"], r.get("ms")
        c["answered"] |= r.get("action") == "answer"
        c["handed_off"] |= bool(r.get("handed_off"))
        if r.get("action") == "escalate" and r.get("reason"):
            c["reasons"].append(r["reason"])
        for key in ("category", "intent", "team", "language", "plan"):
            c[key] = c[key] or r.get(key)
        if r.get("sentiment") == "negative" or c["sentiment"] is None:
            c["sentiment"] = r.get("sentiment") or c["sentiment"]
        c["cost_usd"] += r.get("cost_usd") or 0.0
    return {k: v for k, v in convs.items() if v["messages"]}


def compute(rows: list[dict]) -> dict:
    convs = list(conversations(rows).values())
    messages = [r for r in rows if r["kind"] == "message"]
    n = len(convs)
    resolved = [c for c in convs if c["answered"] and not c["handed_off"]]
    handed = [c for c in convs if c["handed_off"]]
    satisfied = [c for c in convs if c["sentiment"] != "negative"
                 and ((c["answered"] and not c["handed_off"]) or (c["handed_off"] and not c["breach"]))]

    by_language = {}
    for lang in sorted({c["language"] or "unknown" for c in convs}):
        group = [c for c in convs if (c["language"] or "unknown") == lang]
        by_language[lang] = {"conversations": len(group),
                             "ai_resolution": _rate(sum(c["answered"] and not c["handed_off"] for c in group), len(group))}

    sla_by_plan = {}
    for plan in ("free", "starter", "pro", "business", "unknown"):
        group = [c for c in handed if (c["plan"] or "unknown") == plan]
        if group:
            sla_by_plan[plan] = {"handed_off": len(group), "warnings": sum(c["warning"] for c in group),
                                 "breaches": sum(c["breach"] for c in group),
                                 "compliance": _rate(sum(not c["breach"] for c in group), len(group))}

    gaps = Counter(c["category"] or "unclassified" for c in convs if any(r in GAP_REASONS for r in c["reasons"]))
    negative = Counter(c["category"] or "unclassified" for c in convs if c["sentiment"] == "negative")
    first_ms = [c["first_ms"] for c in convs if isinstance(c["first_ms"], int)]
    cost = sum(c["cost_usd"] for c in convs)
    days = sorted({c["start"][:10] for c in convs})
    return {
        "conversations": n,
        "messages": len(messages),
        "answered_messages": sum(r.get("action") == "answer" for r in messages),
        "period": {"first_day": days[0] if days else None, "last_day": days[-1] if days else None, "days": len(days)},
        "ai_resolved": len(resolved),
        "ai_resolution_rate": _rate(len(resolved), n),
        "handed_off": len(handed),
        "handoff_rate": _rate(len(handed), n),
        "handoff_reasons": dict(Counter(r["reason"] for r in messages if r.get("action") == "escalate" and r.get("reason")).most_common()),
        "contact_reasons": dict(Counter(c["category"] or "unclassified" for c in convs).most_common()),
        "intents": dict(Counter(c["intent"] or "unclassified" for c in convs).most_common()),
        "sentiment": dict(Counter(c["sentiment"] or "unclassified" for c in convs).most_common()),
        "negative_by_category": dict(negative.most_common()),
        "knowledge_gaps": dict(gaps.most_common()),
        "by_language": by_language,
        "bot_first_response_ms": {"p50": percentile(first_ms, 50), "p95": percentile(first_ms, 95)},
        "sla": {"handed_off": len(handed), "warnings": sum(c["warning"] for c in handed),
                "breaches": sum(c["breach"] for c in handed),
                "compliance": _rate(sum(not c["breach"] for c in handed), len(handed)), "by_plan": sla_by_plan},
        "cost_usd": round(cost, 4),
        "cost_per_conversation_usd": round(cost / n, 5) if n else None,
        "daily_conversations": dict(sorted(Counter(c["start"][:10] for c in convs).items())),
        "top_articles": dict(Counter(a for r in messages if r.get("cited") for a in r["cited"].split(",")).most_common(10)),
        "csat_estimate": _rate(len(satisfied), n),
    }
