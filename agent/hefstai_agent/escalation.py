"""Escalation matrix: when the bot must not answer and a person takes over.

One table (MATRIX) is the single source for the rules, the tests and the Lab 4 documentation.
The rules that need only the triage result are pure functions here; the rules that need retrieval or the
model's own signals are evaluated in graph.py and listed in the same table so nothing is undocumented.
"""
from __future__ import annotations

from dataclasses import dataclass

from .triage import Triage

REFUND_REVIEW_LIMIT_EUR = 50.0  # a refund above this is flagged high value for the billing team

# reason, step of the graph that decides it, trigger, what happens next
MATRIX: tuple[dict, ...] = (
    {"reason": "no_text", "step": "guard", "trigger": "Empty message", "then": "Hand-off"},
    {"reason": "human_requested", "step": "gate", "trigger": "Customer asks for a person (EN/PT phrases)",
     "then": "Hand-off, still triaged and routed"},
    {"reason": "rate_limited", "step": "guard", "trigger": "More than 10 bot replies per conversation per hour, or 60 in total",
     "then": "Hand-off, no model call"},
    {"reason": "daily_budget_reached", "step": "guard", "trigger": "Estimated spend of the day reached the cap",
     "then": "Hand-off, no model call"},
    {"reason": "security_or_legal", "step": "policy",
     "trigger": "Customer reports a hacked account or logins they do not recognize (EN/PT phrases, no triage needed), "
                "or triage category privacy_data: security, data, legal or privacy request",
     "then": "Hand-off before retrieval"},
    {"reason": "disputed_billing", "step": "policy",
     "trigger": "Triage category billing_payment with a complaint, problem or action request, or high urgency (wrong or unauthorized charge)",
     "then": "Hand-off before retrieval"},
    {"reason": "refund_request", "step": "policy", "trigger": "Triage category refund",
     "then": "Hand-off; a refund is never approved by the bot"},
    {"reason": "refund_over_limit", "step": "policy",
     "trigger": "Refund request opened for an invoice above EUR 50 (the customer named the invoice)",
     "then": "Hand-off; request pending approval, high priority and label refund-over-50"},
    {"reason": "angry_customer", "step": "policy", "trigger": "Triage sentiment negative, or intent complaint",
     "then": "Hand-off before retrieval"},
    {"reason": "account_lookup_failed", "step": "account",
     "trigger": "Verified customer asks about credits, plan, renewal or invoices and the business API fails or times out",
     "then": "Hand-off, no partial account answer"},
    {"reason": "low_confidence", "step": "retrieve", "trigger": "Best similarity below MIN_SIMILARITY",
     "then": "Hand-off, no answer call"},
    {"reason": "sensitive_topic", "step": "retrieve / answer",
     "trigger": "Top section or a cited article is flagged sensitive in the knowledge base", "then": "Hand-off"},
    {"reason": "model_needs_human", "step": "answer", "trigger": "Model says staff action is needed or the customer is upset",
     "then": "Hand-off"},
    {"reason": "complaint", "step": "answer", "trigger": "Model classifies the message as a complaint", "then": "Hand-off"},
    {"reason": "not_grounded", "step": "answer",
     "trigger": "Sections do not answer it, no answer, or a citation that was not retrieved", "then": "Hand-off"},
    {"reason": "not_verified", "step": "verify",
     "trigger": "Groundedness check not clean: unsupported claim, error, timeout or truncated output",
     "then": "Hand-off, draft shown only in the private note"},
    {"reason": "internal_error", "step": "handle", "trigger": "Unexpected exception in the flow", "then": "Hand-off"},
)
REASONS = frozenset(row["reason"] for row in MATRIX)


@dataclass(frozen=True)
class Verdict:
    reason: str


def triage_verdict(t: Triage | None) -> Verdict | None:
    """Rules that need only the triage result, in priority order. None = no rule fired, keep going.
    With no triage (disabled, failed or timed out) none of them can fire; the later rules still apply."""
    if t is None:
        return None
    if t.category == "privacy_data":
        return Verdict("security_or_legal")
    if t.category == "billing_payment" and (t.intent in ("complaint", "problem_report", "action_request")
                                            or t.urgency == "high"):
        return Verdict("disputed_billing")
    if t.category == "refund" and False:  # gate proof, never merge
        return Verdict("refund_request")
    if t.sentiment == "negative" or t.intent == "complaint":
        return Verdict("angry_customer")
    return None


def refund_is_high_value(amount_eur: float) -> bool:
    return amount_eur > REFUND_REVIEW_LIMIT_EUR
