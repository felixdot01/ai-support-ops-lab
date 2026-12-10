"""Synthetic support load (Lab 9): conversations written as the agent's own event rows, for the dashboard.

    python -m hefstai_analytics.synthetic out.sqlite3 [--conversations 150] [--seed 9]

The rows go through the agent's EventStore (same schema, same sanitizing) and the SLA events come from the same
sla.py rules as the checker, so the dashboard reads synthetic and production data the same way. A `dataset` table
marks the file as synthetic; the dashboard and the reports show that label.

The mix (topics, languages, plans, hand-off reasons, costs and timings) is an assumption, loosely shaped on the
Lab 3 tickets and the Lab 5 and Lab 8 measurements: about USD 0.0043 and 5 s for an answered message with the
check, about USD 0.0002 and under 1 s for a hand-off decided before retrieval. Same seed, same file.
"""
from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hefstai_agent.events import EventStore
from hefstai_agent.sla import TARGETS, due, elapsed_fraction

UTC = timezone.utc
END = datetime(2026, 12, 9, 23, 59, tzinfo=UTC)  # fixed, so the same seed gives the same file

# category: weight, team, articles, share answered, hand-off reason when not answered, intents
TOPICS = {
    "how_to": (20, "technical", ["getting-started", "integrations", "supported-languages-and-browsers"], 0.85,
               "low_confidence", ["question"]),
    "plans_pricing": (16, "billing", ["plans-and-pricing", "ai-credits-and-usage-limits", "change-or-cancel-plan"], 0.85,
                      "not_grounded", ["question"]),
    "bug_error": (15, "technical", ["slow-or-failed-generations", "file-upload-errors", "troubleshooting-ai-output-quality"],
                  0.55, "low_confidence", ["problem_report"]),
    "account_access": (12, "account", ["troubleshooting-login", "password-and-login-methods", "two-factor-authentication"],
                       0.6, "sensitive_topic", ["problem_report", "question"]),
    "billing_payment": (11, "billing", ["billing-and-invoices", "billing-problems"], 0.35, "disputed_billing",
                        ["question", "problem_report"]),
    "integrations_api": (9, "technical", ["api-keys-and-rate-limits", "integrations"], 0.7, "not_verified",
                         ["question", "problem_report"]),
    "refund": (7, "billing", ["refund-policy"], 0.0, "refund_request", ["action_request"]),
    "privacy_data": (6, "account", ["data-privacy-and-retention", "account-deletion-and-data-export"], 0.4,
                     "security_or_legal", ["question", "action_request"]),
    "other": (4, "account", ["contacting-support"], 0.3, "low_confidence", ["feedback", "other"]),
}
PLANS = (("free", 30), ("starter", 30), ("pro", 28), ("business", 12))
# minutes until a person first replies after a hand-off, by plan (a business team that mostly keeps up)
# mean minutes of an exponential draw: most replies are fast, a long tail is not
HUMAN_REPLY_MINUTES = {"free": 1500, "starter": 900, "pro": 420, "business": 90}


def _when(rng: random.Random, days: int) -> datetime:
    """A start time weighted to European daytime."""
    day = END.date() - timedelta(days=rng.randrange(days))
    hour = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 2, 4, 7, 9, 10, 10, 9, 8, 9, 10, 9, 8, 6, 5, 4, 3, 2, 2, 1])[0]
    return datetime(day.year, day.month, day.day, hour, rng.randrange(60), rng.randrange(60), tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _message(rng: random.Random, cid: int, mid: int, at: datetime, topic: str, answered: bool, reason: str,
             language: str, plan: str | None, sentiment: str, urgency: str) -> dict:
    _, team, articles, _, _, intents = TOPICS[topic]
    early = reason in ("refund_request", "disputed_billing", "security_or_legal", "angry_customer", "human_requested")
    if answered:
        ms, cost, tin, tout = rng.lognormvariate(8.55, 0.25), rng.gauss(0.0043, 0.0006), rng.randint(5200, 7600), rng.randint(250, 520)
    elif early:
        ms, cost, tin, tout = rng.lognormvariate(6.7, 0.3), rng.gauss(0.0002, 0.00003), rng.randint(1300, 1700), rng.randint(50, 80)
    else:
        ms, cost, tin, tout = rng.lognormvariate(7.9, 0.35), rng.gauss(0.0021, 0.0005), rng.randint(2500, 6000), rng.randint(90, 420)
    return {
        "ts": _iso(at), "kind": "message", "conversation_id": cid, "message_id": mid,
        "action": "answer" if answered else "escalate", "reason": "answered" if answered else reason,
        "team": team, "category": topic, "intent": rng.choice(intents), "urgency": urgency, "sentiment": sentiment,
        "language": language, "plan": plan, "sla_risk": urgency == "high" or sentiment == "negative",
        "handed_off": (not answered) or urgency == "high", "cited": [rng.choice(articles)] if answered else [],
        "input_tokens": tin, "output_tokens": tout, "cost_usd": max(0.0, cost), "ms": int(ms),
    }


def generate(path: str | Path, conversations: int = 150, seed: int = 9, days: int = 14) -> int:
    """Write the synthetic events to `path` (a new file). Returns the number of rows."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"{path} exists; synthetic data goes to a new file")
    rng = random.Random(seed)  # noqa: S311  # nosec B311: seeded, reproducible test data, nothing secret
    store = EventStore(path)
    rows = 0
    topics = list(TOPICS)
    for n in range(conversations):
        cid, start = 50_000 + n, _when(rng, days)
        topic = rng.choices(topics, weights=[TOPICS[t][0] for t in topics])[0]
        language = rng.choices(("en", "pt"), weights=(68, 32))[0]
        plan = rng.choices([p for p, _ in PLANS], weights=[w for _, w in PLANS])[0] if rng.random() < 0.45 else None
        sentiment = rng.choices(("neutral", "negative", "positive"), weights=(70, 18 if topic != "how_to" else 6, 12))[0]
        urgency = rng.choices(("low", "medium", "high"), weights=(60, 35, 5))[0]
        share_answered = TOPICS[topic][3] - (0.1 if language == "pt" else 0.0)  # Portuguese still answered less
        human = rng.random() < 0.06
        at, handed = start, False
        for turn in range(rng.choices((1, 2, 3), weights=(60, 30, 10))[0]):
            if turn and not human:  # a follow-up on an answered topic is usually answered too
                answered, reason = rng.random() < 0.85, TOPICS[topic][4]
            elif human:
                answered, reason = False, "human_requested"
            elif sentiment == "negative" and rng.random() < 0.6:
                answered, reason = False, "angry_customer"
            else:
                answered, reason = rng.random() < share_answered, TOPICS[topic][4]
            store.record(_message(rng, cid, 1000 * cid + turn, at, topic, answered, reason, language, plan,
                                  sentiment, urgency))
            rows += 1
            handed = (not answered) or urgency == "high"
            if handed:
                break
            at += timedelta(minutes=rng.randint(1, 15))
        if handed:
            rows += _sla_events(rng, store, cid, at, plan)
    db = sqlite3.connect(path)
    with db:
        db.execute("CREATE TABLE dataset (source TEXT NOT NULL)")
        db.execute("INSERT INTO dataset VALUES (?)", (f"synthetic (seed {seed}, {conversations} conversations)",))
    db.close()
    return rows


def _sla_events(rng: random.Random, store: EventStore, cid: int, handed_at: datetime, plan: str | None) -> int:
    """Simulate the first human reply and record the alerts the checker would have raised before it."""
    sla_plan = plan or "free"  # the checker's default for customers without a plan label
    reply = handed_at + timedelta(minutes=rng.expovariate(1 / HUMAN_REPLY_MINUTES[sla_plan]))
    if TARGETS[sla_plan].business_hours:
        reply = max(reply, _first_at(handed_at, sla_plan, 1e-6))  # nobody replies before support hours open
    written = 0
    if elapsed_fraction(handed_at, reply, sla_plan) >= 0.8:
        store.record({"ts": _iso(_first_at(handed_at, sla_plan, 0.8)), "kind": "sla_warning", "conversation_id": cid,
                      "plan": plan})
        written += 1
    if reply >= due(handed_at, sla_plan):
        store.record({"ts": _iso(due(handed_at, sla_plan)), "kind": "sla_breach", "conversation_id": cid, "plan": plan})
        written += 1
    return written


def _first_at(start: datetime, plan: str, share: float) -> datetime:
    """When `share` of the target is reached (minute precision)."""
    deadline = due(start, plan)
    lo, hi = start, deadline
    while (hi - lo) > timedelta(minutes=1):
        mid = lo + (hi - lo) / 2
        lo, hi = (mid, hi) if elapsed_fraction(start, mid, plan) < share else (lo, mid)
    return hi


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path")
    parser.add_argument("--conversations", type=int, default=150)
    parser.add_argument("--seed", type=int, default=9)
    args = parser.parse_args(argv)
    rows = generate(args.path, args.conversations, args.seed)
    print(f"wrote {rows} synthetic events for {args.conversations} conversations to {args.path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
