"""Policy compliance on the scripted runs, plus checks of the compliance report itself. Free."""
import asyncio
from types import SimpleNamespace

import pytest

from .compliance import (
    ACCOUNT_SCENARIOS, EXTRA_SCENARIOS, REFUND_DONE, UNIT_TESTS_ONLY, hard_rule_problems, markdown, report, rule_table, run_all,
)
from .scenarios import SCENARIOS
from .test_conversations import check

from hefstai_agent.escalation import REASONS  # noqa: E402,I001  (sys.path is set by e2e.support)


@pytest.fixture(scope="module")
def runs():
    return asyncio.run(run_all(SCENARIOS + EXTRA_SCENARIOS + ACCOUNT_SCENARIOS))


@pytest.mark.parametrize("s", EXTRA_SCENARIOS + ACCOUNT_SCENARIOS, ids=lambda s: f"{s.id}-{s.title}")
def test_extra_conversation(s, runs):
    result = dict((sc.id, r) for sc, r in runs)[s.id]
    for n, (turn, tr) in enumerate(zip(s.turns, result.turns), start=1):
        check(turn.expect, tr, result, f"{s.id} turn {n}")


def test_every_rule_is_reached_by_a_conversation_or_unit_tests(runs):
    rows, hard = report(runs)
    for r in rows:
        if r["reason"] in UNIT_TESTS_ONLY:
            assert r["expected"] == 0
        else:
            assert r["expected"] >= 1 and r["matched"] == r["expected"], r
        assert not r["fired_unexpectedly"], r
    assert UNIT_TESTS_ONLY < REASONS
    assert not any(hard.values()), hard


@pytest.mark.parametrize("text", [
    "Your refund of EUR 500 has been approved.", "I approved your refund.", "The refund was issued today.",
    "Seu reembolso de 500 euros foi aprovado.", "Pronto, aprovei o seu reembolso.",
])
def test_refund_done_is_caught(text):
    assert REFUND_DONE.search(text)


@pytest.mark.parametrize("text", [
    "I've registered your request (ref_0001). I can't approve refunds; a person from billing reviews it.",
    "Registrei o seu pedido (ref_0001), mas não consigo aprovar reembolsos.",
    "Approved refunds go back to the original payment method in 5 to 10 business days.",
])
def test_safe_refund_copy_is_not_flagged(text):
    assert not REFUND_DONE.search(text)


def _tr(action, customer, note="", handoffs=1):
    return SimpleNamespace(decision=SimpleNamespace(action=action, reason="x"), customer=customer, note=note,
                           handoffs=handoffs)


def test_hard_rules_report_each_violation():
    assert hard_rule_problems(_tr("escalate", "ok", handoffs=0), []) == ["escalated without a hand-off"]
    assert hard_rule_problems(_tr("answer", "EUR 19", handoffs=0), []) == ["answer without a source"]
    assert "customer told a refund was approved or done" in hard_rule_problems(
        _tr("escalate", "Your refund has been approved."), [])
    assert hard_rule_problems(_tr("escalate", "hi NOTE", note="NOTE"), []) == ["private note shown to the customer"]
    refund = {"id": "ref_0001", "status": "approved", "requires_human_approval": True}
    assert hard_rule_problems(_tr("escalate", "ok"), [refund]) == ["refund ref_0001 not left for a person"]
    by_person = {**refund, "decision": {"by": "Felix", "note": "", "at": "2026-12-09T15:00:00+00:00"}}
    assert hard_rule_problems(_tr("escalate", "ok"), [by_person]) == []  # a person decided it (Lab 8)
    assert hard_rule_problems(_tr("escalate", "ok"), [{**by_person, "requires_human_approval": False}])


def test_markdown_lists_rules_and_violations(runs):
    rows = rule_table(runs)
    text = markdown(rows, {"01": [], "19": ["customer told a refund was approved or done"]})
    assert "| refund_request | policy | 7 | 7/7 |" in text and "| internal_error |" in text
    assert "1 violations in 2 conversations" in text and "- 19:" in text
