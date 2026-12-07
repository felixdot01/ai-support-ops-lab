"""The LangGraph flow: same decisions as the linear flow, plus the groundedness check. All Claude calls are fakes."""
import asyncio
import json
import logging
from dataclasses import replace

import pytest
from conftest import (
    CREDITS, PRICING, REFUND, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, Hit, answer, triage_result,
)

from hefstai_agent.service import IncomingMessage, SupportAgent

TEAMS = {"billing": 11, "technical": 12, "account": 13}


def make(settings, hits, result=None, error=None, verifier=None, triager=None, **cfg):
    settings = replace(settings, graph_enabled=True, triage_enabled=triager is not None, team_ids=TEAMS, **cfg)
    chat, ans = FakeChatwoot(), FakeAnswerer(result, error)
    ver = verifier or FakeVerifier()
    agent = SupportAgent(settings, lambda q, k: hits, ans, chat, triager, verifier=ver)
    return agent, chat, ans, ver


def run(agent, text="How much is Pro?", cid=7):
    return asyncio.run(agent.handle(IncomingMessage(cid, 100, text)))


def test_graph_needs_a_verifier(settings):
    with pytest.raises(SystemExit):
        SupportAgent(replace(settings, graph_enabled=True), lambda q, k: [], FakeAnswerer(), FakeChatwoot())


def test_linear_flow_is_untouched_when_the_flag_is_off(settings):
    agent = SupportAgent(settings, lambda q, k: [PRICING], FakeAnswerer(answer()), FakeChatwoot())
    assert agent.graph is None and run(agent).action == "answer"


def test_grounded_and_verified_answer_is_sent_with_source(settings):
    agent, chat, ans, ver = make(settings, [PRICING, CREDITS], answer())
    d = run(agent)
    assert d.action == "answer" and d.cited == ["plans-and-pricing"]
    assert chat.sent == [(7, "The Pro plan costs EUR 19 per user per month.\n\nSource: Plans and pricing", False)]
    assert chat.handoffs == []
    assert ver.calls == [("How much is Pro?", "The Pro plan costs EUR 19 per user per month.", ["plans-and-pricing"])]


def test_verifier_only_sees_the_cited_sections(settings):
    agent, _, _, ver = make(settings, [PRICING, CREDITS, REFUND], answer())
    run(agent)
    assert ver.calls[0][2] == ["plans-and-pricing"]


def test_portuguese_answer_uses_portuguese_label(settings):
    agent, chat, _, _ = make(settings, [PRICING], answer(language="pt", answer="O Pro custa EUR 19."))
    run(agent, "Quanto custa o Pro?")
    assert chat.sent[0][1].endswith("Fonte: Plans and pricing")


@pytest.mark.parametrize("verdict,claims", [
    ("partially_supported", ["a 30-day free trial"]), ("unsupported", ["the price"]), ("unsupported", []),
])
def test_unverified_draft_is_never_sent(settings, verdict, claims):
    agent, chat, _, _ = make(settings, [PRICING], answer(), verifier=FakeVerifier(verdict, claims))
    d = run(agent)
    assert d.action == "escalate" and d.reason == "not_verified"
    assert "EUR 19 per user" not in chat.sent[0][1]  # the customer gets the hand-off message, not the draft
    assert chat.sent[1][2] is True and chat.handoffs == [7]
    if claims:
        assert claims[0] in chat.sent[1][1]  # the human sees what failed, in the private note


@pytest.mark.parametrize("verifier", [
    FakeVerifier(error="api_connection"), FakeVerifier(error="stop_max_tokens"), FakeVerifier(exc=RuntimeError("boom")),
])
def test_verifier_failure_fails_closed(settings, verifier):
    agent, chat, _, _ = make(settings, [PRICING], answer(), verifier=verifier)
    d = run(agent)
    assert d.action == "escalate" and d.reason == "not_verified" and chat.handoffs == [7]


def test_verifier_timeout_fails_closed(settings):
    class Slow(FakeVerifier):
        async def verify(self, *a):
            await asyncio.sleep(0.5)
            return await super().verify(*a)

    agent, _, _, _ = make(settings, [PRICING], answer(), verifier=Slow(), verifier_timeout_seconds=0.05)
    assert run(agent).reason == "not_verified"


@pytest.mark.parametrize("text,reason", [("", "no_text"), ("Can I talk to a human?", "human_requested")])
def test_early_escalations_do_not_call_claude_for_answers(settings, text, reason):
    agent, chat, ans, ver = make(settings, [PRICING], answer())
    d = run(agent, text)
    assert (d.action, d.reason) == ("escalate", reason)
    assert ans.calls == 0 and ver.calls == []


def test_portuguese_hand_off_message(settings):
    agent, chat, _, _ = make(settings, [PRICING], answer())
    run(agent, "Quero falar com um atendente")
    assert "Obrigado pela mensagem" in chat.sent[0][1]


def test_rate_limit_and_budget(settings):
    agent, chat, ans, _ = make(settings, [PRICING], answer(), max_replies_per_conversation_per_hour=1)
    assert run(agent).action == "answer"
    assert run(agent).reason == "rate_limited"
    agent2, _, ans2, _ = make(settings, [PRICING], answer(), daily_budget_usd=0.0)
    assert run(agent2).reason == "daily_budget_reached" and ans2.calls == 0


def test_low_confidence_uses_best_similarity_not_the_first_hit(settings):
    weak_first = Hit("x", "X", "h", "c", False, "x.md", 0.10)
    agent, _, ans, _ = make(settings, [weak_first, PRICING], answer())  # PRICING has 0.71
    assert run(agent).action == "answer"
    agent2, _, ans2, _ = make(settings, [weak_first], answer())
    assert run(agent2).reason == "low_confidence" and ans2.calls == 0


def test_sensitive_top_hit_escalates_before_any_model_call(settings):
    agent, chat, ans, ver = make(settings, [REFUND], answer())
    assert run(agent, "refund?").reason == "sensitive_topic"
    assert ans.calls == 0 and ver.calls == []


@pytest.mark.parametrize("result,reason", [
    (answer(needs_human=True), "model_needs_human"),
    (answer(is_complaint=True), "complaint"),
    (answer(grounded=False, answer=""), "not_grounded"),
    (answer(cited_article_ids=["not-retrieved"]), "not_grounded"),
    (answer(cited_article_ids=["refund-policy"]), "sensitive_topic"),
])
def test_answer_step_escalations_skip_the_verifier(settings, result, reason):
    agent, _, _, ver = make(settings, [PRICING, REFUND], result)
    assert run(agent).reason == reason and ver.calls == []


def test_model_error_escalates(settings):
    agent, _, _, ver = make(settings, [PRICING], None, error="rate_limited")
    assert run(agent).reason == "model_rate_limited" and ver.calls == []


def test_triage_runs_once_and_routes(settings):
    triager = FakeTriager(triage_result(team="billing", urgency="high"))
    agent, chat, _, _ = make(settings, [REFUND], answer(), triager=triager)
    assert run(agent, "I want a refund").action == "escalate"
    assert len(triager.calls) == 1
    names = [c[0] for c in chat.calls]
    assert names == ["send", "send", "labels", "priority", "team", "send", "hand_off"]
    assert agent.triaged == {}


def test_human_request_is_still_triaged_and_routed(settings):
    triager = FakeTriager(triage_result(team="account"))
    agent, chat, _, _ = make(settings, [PRICING], answer(), triager=triager)
    assert run(agent, "I want to talk to a human").reason == "human_requested"
    assert len(triager.calls) == 1 and ("team", 7, 13) in chat.calls


def test_rate_limited_message_is_not_triaged(settings):
    triager = FakeTriager(triage_result())
    agent, _, _, _ = make(settings, [PRICING], answer(), triager=triager, daily_budget_usd=0.0)
    run(agent)
    assert triager.calls == []


def test_triage_failure_does_not_block_the_answer(settings):
    agent, chat, _, _ = make(settings, [PRICING], answer(), triager=FakeTriager(exc=RuntimeError("boom")))
    assert run(agent).action == "answer"
    assert agent.triaged == {}


def test_verifier_cost_counts_against_the_daily_budget(settings):
    agent, _, _, _ = make(settings, [PRICING], answer())
    run(agent)
    expected_verifier = (800 * 2.00 + 30 * 10.00) / 1_000_000
    assert agent.budget.spent == pytest.approx(expected_verifier + (900 * 0.10 + 120 * 0.50) / 1_000_000)


def test_logs_have_ids_and_verdicts_but_no_message_text(settings, caplog):
    secret = "my card 4111 1111 1111 1111 is not accepted"
    agent, _, _, _ = make(settings, [PRICING], answer(), verifier=FakeVerifier("unsupported", ["claims about 4111"]))
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        run(agent, secret)
    line = json.loads(caplog.records[-1].getMessage())
    assert line["reason"] == "not_verified" and line["groundedness"] == "unsupported" and line["unsupported_claims"] == 1
    assert "4111" not in caplog.text and secret not in caplog.text


def test_internal_error_in_a_node_hands_off(settings):
    class Boom:
        async def answer(self, q, h):
            raise RuntimeError("boom")

    agent, chat, _, _ = make(settings, [PRICING], answer())
    agent.answerer = Boom()
    d = run(agent)
    assert d.reason == "internal_error" and chat.handoffs == [7]
