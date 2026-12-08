import asyncio
import re
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import PRICING, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result

from hefstai_agent.escalation import MATRIX, REASONS, refund_is_high_value, triage_verdict
from hefstai_agent.service import IncomingMessage, SupportAgent

SRC = Path(__file__).resolve().parents[1] / "hefstai_agent"


@pytest.mark.parametrize("fields,reason", [
    (dict(category="privacy_data"), "security_or_legal"),
    (dict(category="privacy_data", intent="question", sentiment="positive"), "security_or_legal"),
    (dict(category="billing_payment", intent="complaint", sentiment="negative"), "disputed_billing"),
    (dict(category="billing_payment", intent="problem_report"), "disputed_billing"),
    (dict(category="billing_payment", intent="action_request"), "disputed_billing"),
    (dict(category="billing_payment", intent="question", urgency="high"), "disputed_billing"),
    (dict(category="refund", intent="action_request"), "refund_request"),
    (dict(category="refund", intent="question", sentiment="neutral"), "refund_request"),
    (dict(category="how_to", sentiment="negative"), "angry_customer"),
    (dict(category="plans_pricing", intent="complaint"), "angry_customer"),
])
def test_triage_rules_fire(fields, reason):
    v = triage_verdict(triage_result(**fields))
    assert v is not None and v.reason == reason


@pytest.mark.parametrize("fields", [
    dict(category="plans_pricing", intent="question"),
    dict(category="billing_payment", intent="question"),  # a plain billing question goes on to retrieval
    dict(category="how_to", intent="feedback", sentiment="positive"),
    dict(category="bug_error", intent="problem_report", urgency="medium"),
    dict(category="integrations_api"),
])
def test_ordinary_messages_pass_the_triage_rules(fields):
    assert triage_verdict(triage_result(**fields)) is None


def test_no_triage_means_no_triage_rule():
    assert triage_verdict(None) is None


def test_rule_order_security_before_billing_before_refund_before_anger():
    angry_security = triage_result(category="privacy_data", sentiment="negative", intent="complaint")
    assert triage_verdict(angry_security).reason == "security_or_legal"
    angry_refund = triage_result(category="refund", sentiment="negative", intent="complaint")
    assert triage_verdict(angry_refund).reason == "refund_request"


def test_refund_limit_is_strictly_above_50():
    assert not refund_is_high_value(50.0) and refund_is_high_value(50.01) and not refund_is_high_value(9)


def test_matrix_is_well_formed():
    assert len(REASONS) == len(MATRIX)  # no duplicate reasons
    for row in MATRIX:
        assert set(row) == {"reason", "step", "trigger", "then"} and all(row.values())


def test_every_reason_used_in_the_code_is_in_the_matrix():
    used = set()
    for name in ("graph.py", "service.py", "escalation.py"):
        used |= set(re.findall(r'escalate\((?:state, )?"([a-z_]+)"', (SRC / name).read_text()))
        used |= set(re.findall(r'Verdict\("([a-z_]+)"\)', (SRC / name).read_text()))
    used.add("internal_error")  # raised by SupportAgent.handle
    assert used == REASONS, (used - REASONS, REASONS - used)  # no undocumented reason, no stale matrix row


def make(settings, triage, hits=(PRICING,)):
    settings = replace(settings, graph_enabled=True, triage_enabled=True)
    chat, ans, ver = FakeChatwoot(), FakeAnswerer(answer()), FakeVerifier()
    agent = SupportAgent(settings, lambda q, k: list(hits), ans, chat, FakeTriager(triage), verifier=ver)
    return agent, chat, ans, ver


@pytest.mark.parametrize("fields,reason", [
    (dict(category="privacy_data", team="account"), "security_or_legal"),
    (dict(category="billing_payment", intent="complaint", team="billing"), "disputed_billing"),
    (dict(category="refund", intent="action_request", team="billing"), "refund_request"),
    (dict(sentiment="negative"), "angry_customer"),
])
def test_graph_escalates_before_retrieval_and_without_model_calls(settings, fields, reason):
    retrieved = []
    agent, chat, ans, ver = make(settings, triage_result(**fields))
    agent.retrieve = lambda q, k: retrieved.append(q) or [PRICING]
    d = asyncio.run(agent.handle(IncomingMessage(7, 100, "some message")))
    assert (d.action, d.reason) == ("escalate", reason)
    assert retrieved == [] and ans.calls == 0 and ver.calls == []
    assert chat.handoffs == [7] and chat.sent[1][2] is True  # private note for the person
    assert reason.replace("_", " ") in chat.sent[1][1]


def test_escalated_conversation_is_still_routed(settings):
    agent, chat, _, _ = make(settings, triage_result(category="refund", intent="action_request", team="billing", urgency="high"))
    asyncio.run(agent.handle(IncomingMessage(7, 100, "refund please")))
    names = [c[0] for c in chat.calls]
    assert names == ["send", "send", "labels", "priority", "send", "hand_off"]  # no team ids configured here
    assert ("priority", 7, "high") in chat.calls


def test_ordinary_question_still_answered(settings):
    agent, chat, ans, ver = make(settings, triage_result())
    assert asyncio.run(agent.handle(IncomingMessage(7, 100, "How much is Pro?"))).action == "answer"
    assert ans.calls == 1 and len(ver.calls) == 1


@pytest.mark.parametrize("triage", [
    # what the real triage returned in the first paid run (Lab 5): account_access + negative = anger rule only
    triage_result(category="account_access", intent="problem_report", urgency="high", sentiment="negative",
                  team="account"),
    None,  # triage off, failed or timed out: the text rule still holds
])
def test_reported_compromise_is_a_security_issue_with_or_without_triage(settings, triage):
    retrieved = []
    agent, chat, ans, ver = make(settings, triage)
    agent.retrieve = lambda q, k: retrieved.append(q) or [PRICING]
    d = asyncio.run(agent.handle(IncomingMessage(7, 100, "I think someone hacked my account, there are logins "
                                                            "I do not recognize.")))
    assert (d.action, d.reason) == ("escalate", "security_or_legal")
    assert retrieved == [] and ans.calls == 0 and ver.calls == []
