import asyncio
import json
import logging
from dataclasses import replace

import pytest
from conftest import PRICING, REFUND, FakeAnswerer, FakeChatwoot, FakeTriager, answer, triage_result

from hefstai_agent.service import IncomingMessage, SupportAgent

TEAMS = {"billing": 11, "technical": 12, "account": 13}
SECRET_TEXT = "my card 4111 1111 1111 1111 was charged twice"


def make(settings, hits, triager, chat=None, result=None, **cfg):
    settings = replace(settings, triage_enabled=True, team_ids=TEAMS, **cfg)
    chat = chat or FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: hits, FakeAnswerer(result or answer()), chat, triager)
    return agent, chat


def run(agent, text="How much is Pro?", cid=7):
    return asyncio.run(agent.handle(IncomingMessage(cid, 100, text)))


def names(chat):
    return [c[0] for c in chat.calls]


def test_escalation_order_is_reply_note_routing_then_hand_off(settings):
    agent, chat = make(settings, [REFUND], FakeTriager(triage_result(team="billing", urgency="high")))
    assert run(agent, "I want a refund").action == "escalate"
    assert names(chat) == ["send", "send", "labels", "priority", "team", "send", "hand_off"]
    assert ("team", 7, 11) in chat.calls and ("priority", 7, "high") in chat.calls


def test_answered_message_is_routed_without_hand_off(settings):
    agent, chat = make(settings, [PRICING], FakeTriager(triage_result()))
    assert run(agent).action == "answer"
    assert names(chat) == ["send", "labels", "priority", "team", "send"]
    assert chat.handoffs == []


@pytest.mark.parametrize("triager", [
    FakeTriager(exc=RuntimeError("boom")),
    FakeTriager(error="api_connection"),
    FakeTriager(delay=0.5),
])
def test_triage_failure_never_blocks_reply_or_hand_off(settings, triager):
    agent, chat = make(settings, [REFUND], triager, triage_timeout_seconds=0.05)
    run(agent, "I want a refund")
    assert names(chat) == ["send", "send", "hand_off"]


def test_one_failing_routing_action_does_not_stop_the_others(settings):
    agent, chat = make(settings, [REFUND], FakeTriager(triage_result()), chat=FakeChatwoot(fail={"labels", "priority"}))
    run(agent, "I want a refund")
    assert ("team", 7, 11) in chat.calls and chat.handoffs == [7]
    assert names(chat)[-1] == "hand_off"


def test_team_without_id_is_not_assigned(settings):
    agent, chat = make(settings, [PRICING], FakeTriager(triage_result()))
    agent.s = replace(agent.s, team_ids={})
    run(agent)
    assert "team" not in names(chat)


def test_empty_message_is_not_triaged(settings):
    triager = FakeTriager(triage_result())
    agent, _ = make(settings, [PRICING], triager)
    run(agent, "   ")
    assert triager.calls == []


def test_human_request_is_still_triaged_so_it_reaches_the_right_team(settings):
    triager = FakeTriager(triage_result(team="account"))
    agent, chat = make(settings, [PRICING], triager)
    run(agent, "Quero falar com um atendente sobre minha conta")
    assert len(triager.calls) == 1 and ("team", 7, 13) in chat.calls


def test_rate_limited_and_budget_exhausted_skip_triage(settings):
    triager = FakeTriager(triage_result())
    agent, chat = make(settings, [PRICING], triager, max_replies_per_conversation_per_hour=1)
    run(agent)
    assert len(triager.calls) == 1
    run(agent, "And Starter?")  # rate limited
    assert len(triager.calls) == 1
    agent2, _ = make(settings, [PRICING], triager, daily_budget_usd=0.0)
    run(agent2)
    assert len(triager.calls) == 1


def test_no_triager_keeps_previous_behaviour(settings):
    agent, chat = make(settings, [REFUND], None)
    run(agent, "I want a refund")
    assert names(chat) == ["send", "send", "hand_off"]


def test_triage_cost_is_added_to_the_daily_budget(settings):
    agent, _ = make(settings, [PRICING], FakeTriager(triage_result()), triage_price_input_per_mtok=1.0,
                    triage_price_output_per_mtok=2.0)
    run(agent)
    answer_cost = (900 * settings.price_input_per_mtok + 120 * settings.price_output_per_mtok) / 1e6
    assert agent.budget.spent == pytest.approx(answer_cost + (500 * 1.0 + 60 * 2.0) / 1e6)


def test_logs_have_triage_fields_but_never_the_customer_text(settings, caplog):
    agent, _ = make(settings, [REFUND], FakeTriager(triage_result(urgency="high")))
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        run(agent, SECRET_TEXT)
    line = json.loads(caplog.records[-1].getMessage())
    assert line["triage"]["urgency"] == "high" and line["sla_risk"] is True
    assert "triage_ms" in line and "triage_cost_usd" in line
    assert "4111" not in caplog.text and "charged" not in caplog.text


def test_answered_message_at_sla_risk_is_also_handed_to_people(settings, caplog):
    agent, chat = make(settings, [PRICING], FakeTriager(triage_result(team="account", urgency="high")))
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        assert run(agent, "I cannot log in and have a deadline in 30 minutes").action == "answer"
    assert names(chat) == ["send", "labels", "priority", "team", "send", "hand_off"]
    assert chat.handoffs == [7]
    assert json.loads(caplog.records[-1].getMessage())["sla_handoff"] is True


def test_answered_complaint_with_negative_sentiment_is_handed_off(settings):
    t = triage_result(intent="complaint", sentiment="negative", urgency="medium")
    agent, chat = make(settings, [PRICING], FakeTriager(t))
    run(agent)
    assert chat.handoffs == [7]


def test_answered_message_without_risk_stays_with_the_bot(settings):
    agent, chat = make(settings, [PRICING], FakeTriager(triage_result(urgency="medium", intent="problem_report")))
    run(agent)
    assert chat.handoffs == []


def test_failed_triage_does_not_hand_off_an_answered_message(settings):
    agent, chat = make(settings, [PRICING], FakeTriager(error="api_connection"))
    run(agent)
    assert chat.handoffs == [] and names(chat) == ["send"]


def test_escalated_message_is_not_marked_as_sla_handoff(settings, caplog):
    agent, _ = make(settings, [REFUND], FakeTriager(triage_result(urgency="high")))
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        run(agent, "I want a refund")
    assert json.loads(caplog.records[-1].getMessage())["sla_handoff"] is False


class ExplodingAnswerer:
    async def answer(self, question, hits):
        raise RuntimeError("unexpected")


def test_unexpected_error_in_decide_still_hands_off_without_logging_text(settings, caplog):
    agent, chat = make(settings, [PRICING], FakeTriager(triage_result()))
    agent.answerer = ExplodingAnswerer()
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        d = run(agent, SECRET_TEXT)
    assert d.action == "escalate" and d.reason == "internal_error"
    assert names(chat) == ["send", "send", "labels", "priority", "team", "send", "hand_off"]
    line = json.loads(caplog.records[-1].getMessage())
    assert line["decide_error"] == "RuntimeError" and "4111" not in caplog.text
