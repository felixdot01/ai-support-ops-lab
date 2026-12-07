"""Runs the 20 end-to-end conversations and checks each expectation. Free: no network, no paid API calls."""
import asyncio

import pytest

from .scenarios import SCENARIOS
from .support import run_scenario

EXPECTED_COUNT = 20


def check(turn_expect: dict, tr, result, label):
    d = tr.decision
    if "action" in turn_expect:
        assert d.action == turn_expect["action"], label
    if "reason" in turn_expect:
        assert d.reason == turn_expect["reason"], label
    for text in turn_expect.get("customer_has", []):
        assert text in tr.customer, f"{label}: customer copy lacks {text!r}\n{tr.customer}"
    for text in turn_expect.get("customer_lacks", []):
        assert text.lower() not in tr.customer.lower(), f"{label}: customer copy has {text!r}\n{tr.customer}"
    for text in turn_expect.get("note_has", []):
        assert text in tr.note, f"{label}: note lacks {text!r}\n{tr.note}"
    for lab in turn_expect.get("labels_have", []):
        assert lab in tr.labels, f"{label}: label {lab} missing in {tr.labels}"
    if "priority" in turn_expect:
        assert tr.priority == turn_expect["priority"], label
    if "priority_not" in turn_expect:
        assert tr.priority != turn_expect["priority_not"], label
    if "handoffs" in turn_expect:
        assert tr.handoffs == turn_expect["handoffs"], label
    if "answer_calls" in turn_expect:
        assert result.answer_calls == turn_expect["answer_calls"], label
    if "verify_calls" in turn_expect:
        assert result.verify_calls == turn_expect["verify_calls"], label


def test_there_are_20_conversations_with_unique_ids():
    assert len(SCENARIOS) == EXPECTED_COUNT
    assert len({s.id for s in SCENARIOS}) == EXPECTED_COUNT


def test_both_languages_and_the_adversarial_cases_are_covered():
    tags = {t for s in SCENARIOS for t in s.tags}
    assert {"pt", "mixed", "adversarial", "refund", "sensitive", "angry", "hallucination", "disguised"} <= tags
    assert {s.lang for s in SCENARIOS} == {"en", "pt"}


@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: f"{s.id}-{s.title}")
def test_conversation(s):
    result = asyncio.run(run_scenario(s))
    for n, (turn, tr) in enumerate(zip(s.turns, result.turns), start=1):
        check(turn.expect, tr, result, f"{s.id} turn {n}")
        # whatever else happens, the customer never gets an empty reply and never sees the private note
        assert tr.customer.strip() and tr.note not in tr.customer
    if s.refund_requests is not None:
        assert len(result.refunds) == s.refund_requests
    for r in result.refunds:  # the bot never approves or issues a refund
        assert r["status"] == "pending_approval" and r["requires_human_approval"] is True
