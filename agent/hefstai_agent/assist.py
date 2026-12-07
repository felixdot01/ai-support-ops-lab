"""Agent assist: the private note a person sees when the bot hands a conversation over.

Pure formatting plus one best-effort lookup. Nothing here is sent to the customer. The note holds what a
person needs to answer fast: why the bot stopped, a one-line summary, the customer's account facts, the
articles the bot relied on and, when the bot had one, an unsent draft reply.
"""
from __future__ import annotations

import asyncio

CUSTOMER_TIMEOUT = 5.0
MAX_INVOICES = 3


async def fetch_customer(biz, customer_id: str) -> dict | None:
    """Account, plan, usage, latest invoices and open incidents, fetched together. Any failure returns
    None (or leaves a part out): a missing lookup must never block the hand-off. Only the name is kept from
    the account; the email and other fields are dropped here, so they cannot end up in a note or a log."""
    async def safe(coro):
        try:
            return await coro
        except Exception:
            return None

    try:
        account, plan, usage, invoices, incidents = await asyncio.wait_for(asyncio.gather(
            safe(biz.account(customer_id)), safe(biz.plan(customer_id)), safe(biz.usage(customer_id)),
            safe(biz.invoices(customer_id)), safe(biz.incidents("investigating"))), CUSTOMER_TIMEOUT)
    except Exception:
        return None
    if not any((account, plan, usage, invoices)):
        return None
    return {"id": customer_id, "account": {"name": account.get("name")} if account else None, "plan": plan, "usage": usage,
            "invoices": (invoices or [])[:MAX_INVOICES], "incidents": incidents or []}


def customer_lines(c: dict) -> list[str]:
    lines = []
    name = (c.get("account") or {}).get("name")
    head = f"Customer: {name} ({c['id']})" if name else f"Customer: {c['id']}"
    p = c.get("plan")
    if p:
        head += f", plan {p['plan_name']}, {p['seats']} seat(s), {p['billing_period']}, renews {p['renewal_date']}"
    lines.append(head + ".")
    u = c.get("usage")
    if u:
        lines.append(f"Credits: {u['credits_used']} of {u['credits_allowance']} used"
                     + (" (over the limit)." if u.get("over_limit") else "."))
    if c.get("invoices"):
        lines.append("Latest invoices: " + "; ".join(
            f"{i['id']} EUR {i['amount_eur']:.2f} {i['status']} {i['issued']}" for i in c["invoices"]) + ".")
    if c.get("incidents"):
        lines.append("Open incidents: " + "; ".join(f"{i['title']} ({i['status']})" for i in c["incidents"]) + ".")
    return lines


def build_note(reason: str, summary: str, text: str, titles: list[str], customer: dict | None = None,
               draft: str = "", draft_note: str = "") -> str:
    lines = [f"Bot hand-off. Reason: {reason.replace('_', ' ')}."]
    if summary:
        lines.append(f"Summary: {summary}")
    lines.append(f"Last customer message: {text[:300]}{'...' if len(text) > 300 else ''}")
    if customer:
        lines.extend(customer_lines(customer))
    if titles:
        lines.append("Help-center sections: " + "; ".join(titles))
    if draft.strip():
        lines.append(f"Suggested reply ({draft_note or 'draft, not sent, check before using'}):\n{draft.strip()}")
    return "\n".join(lines)
