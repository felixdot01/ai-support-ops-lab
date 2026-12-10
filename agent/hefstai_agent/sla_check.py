"""SLA checker (Lab 9): warn people before a first-reply target is missed. Run from cron, one pass per run:

    docker compose run --rm agent python -m hefstai_agent.sla_check

For each conversation waiting for people (status open), Chatwoot's `waiting_since` is the time the customer
has been waiting for a reply. The plan comes from the plan-<name> label the agent adds at hand-off for a
verified customer; without one, SLA_DEFAULT_PLAN applies (default free, the most lenient target).

    80% of the target used  -> label sla-warning, priority urgent, a private note with the due time
    target passed           -> label sla-breached, priority urgent, a private note

Each alert happens once per conversation: the label is the record, and an event row (sla_warning or
sla_breach, no text) feeds the dashboard. Output is counts only. Needs a Chatwoot token that can list
conversations (SLA_CHATWOOT_TOKEN, an agent-role user, never an administrator; it falls back to
CHATWOOT_BOT_TOKEN).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from .events import PLANS, NullEventStore, build_event_store
from .sla import TARGETS, WARN_AT, due, elapsed_fraction, status, to_cet

log = logging.getLogger("hefstai_agent")

MAX_PAGES = 40  # 1,000 open conversations, far above this lab's volume
WARNING_LABEL, BREACH_LABEL = "sla-warning", "sla-breached"
PLAN_LABEL = re.compile(r"^plan-(free|starter|pro|business)$")


@dataclass
class Alert:
    conversation_id: int
    kind: str  # sla_warning | sla_breach
    plan: str
    note: str


def plan_of(labels: list, default: str) -> str:
    for label in labels or []:
        m = PLAN_LABEL.match(label) if isinstance(label, str) else None
        if m:
            return m.group(1)
    return default


def alert_for(conversation: dict, now: datetime, default_plan: str, warn_at: float = WARN_AT) -> Alert | None:
    """The alert this conversation needs now, or None. Pure: reads only ids, labels and timestamps."""
    cid, waiting = conversation.get("id"), conversation.get("waiting_since")
    if type(cid) is not int or type(waiting) is not int or waiting <= 0:
        return None  # not waiting for a reply
    labels = [x for x in conversation.get("labels") or [] if isinstance(x, str)]
    plan = plan_of(labels, default_plan)
    start = datetime.fromtimestamp(waiting, timezone.utc)
    state = status(start, now, plan, warn_at)
    deadline = to_cet(due(start, plan)).strftime("%a %d %b %H:%M")
    target = TARGETS[plan]
    rule = f"{target.hours:g} {'business ' if target.business_hours else ''}hours, plan {plan}"
    if state == "breach" and BREACH_LABEL not in labels:
        return Alert(cid, "sla_breach", plan,
                     f"SLA breached: the first reply was due {deadline} CET ({rule}). Reply now.")
    if state == "warning" and WARNING_LABEL not in labels and BREACH_LABEL not in labels:
        used = int(100 * elapsed_fraction(start, now, plan))
        return Alert(cid, "sla_warning", plan,
                     f"SLA warning: {used}% of the first-reply target used. Due {deadline} CET ({rule}).")
    return None


async def apply(chatwoot, alert: Alert, events) -> list[str]:
    """Label, priority and note; each step isolated. Returns the failed steps (error types only)."""
    errors = []
    label = BREACH_LABEL if alert.kind == "sla_breach" else WARNING_LABEL
    for name, call in (("labels", chatwoot.add_labels(alert.conversation_id, [label])),
                       ("priority", chatwoot.set_priority(alert.conversation_id, "urgent")),
                       ("note", chatwoot.send_message(alert.conversation_id, alert.note, private=True))):
        try:
            await call
        except Exception as e:
            errors.append(f"{name}:{type(e).__name__}")
    if not errors or not errors[0].startswith("labels"):
        events.record({"kind": alert.kind, "conversation_id": alert.conversation_id, "plan": alert.plan})
    return errors


async def run_once(chatwoot, events=None, now: datetime | None = None, default_plan: str = "free",
                   warn_at: float = WARN_AT) -> dict:
    events = events or NullEventStore()
    now = now or datetime.now(timezone.utc)
    counts = {"open": 0, "sla_warning": 0, "sla_breach": 0, "errors": 0}
    for page in range(1, MAX_PAGES + 1):
        conversations = await chatwoot.open_conversations(page)
        if not conversations:
            break
        for conversation in conversations:
            counts["open"] += 1
            alert = alert_for(conversation, now, default_plan, warn_at)
            if alert is None:
                continue
            errors = await apply(chatwoot, alert, events)
            counts[alert.kind] += 1
            if errors:
                counts["errors"] += 1
                log.warning(json.dumps({"sla_alert_errors": errors, "conversation": alert.conversation_id}))
    return counts


def main() -> int:
    from .chatwoot import ChatwootClient
    from .retry import RetryPolicy

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    env = os.environ.get
    token = env("SLA_CHATWOOT_TOKEN", "") or env("CHATWOOT_BOT_TOKEN", "")
    account = env("CHATWOOT_ACCOUNT_ID", "")
    if not token or not account.isdigit():
        print("sla_check: CHATWOOT_ACCOUNT_ID and SLA_CHATWOOT_TOKEN (or CHATWOOT_BOT_TOKEN) are required", file=sys.stderr)
        return 2
    default_plan = env("SLA_DEFAULT_PLAN", "free").strip().lower()
    if default_plan not in PLANS:
        print(f"sla_check: SLA_DEFAULT_PLAN must be one of {', '.join(PLANS)}", file=sys.stderr)
        return 2
    warn_at = float(env("SLA_WARN_AT", str(WARN_AT)))
    chatwoot = ChatwootClient(env("CHATWOOT_BASE_URL", "http://127.0.0.1:3000").rstrip("/"), int(account), token,
                              retry=RetryPolicy(attempts=3, base_seconds=0.5))

    async def go():
        try:
            return await run_once(chatwoot, build_event_store(env("EVENTS_DB_PATH", "").strip()),
                                  default_plan=default_plan, warn_at=warn_at)
        finally:
            await chatwoot.aclose()

    try:
        counts = asyncio.run(go())
    except Exception as e:  # listing failed: report the type only and let cron try again
        log.error(json.dumps({"sla_check_error": type(e).__name__}))
        return 1
    log.info(json.dumps({"sla_check": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
