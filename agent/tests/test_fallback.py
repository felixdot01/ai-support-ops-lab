"""Fallback to a person when Chatwoot calls fail (Lab 7). The customer is never left with a silent bot."""
import asyncio
import json

import pytest
from conftest import PRICING, REFUND, FakeAnswerer, FakeChatwoot, answer

from hefstai_agent.service import REPLY_FAILED_NOTE, IncomingMessage, SupportAgent

TEXT = "How much is Pro?"


def run(settings, hits, fail, caplog, text=TEXT):
    chat = FakeChatwoot(fail=fail)
    agent = SupportAgent(settings, lambda q, k: hits, FakeAnswerer(answer()), chat)
    with caplog.at_level("INFO", logger="hefstai_agent"):
        decision = asyncio.run(agent.handle(IncomingMessage(7, 100, text)))
    return decision, chat, json.loads(caplog.records[-1].getMessage())


def test_answer_whose_reply_fails_goes_to_a_person_with_a_note(settings, caplog):
    decision, chat, log = run(settings, [PRICING], {"reply"}, caplog)
    assert decision.action == "answer"
    assert chat.handoffs == [7]
    notes = [c for _, c, private in chat.sent if private]
    assert notes == [REPLY_FAILED_NOTE]
    assert log["fallback"] == "reply_failed" and log["sla_handoff"] is False
    assert log["chatwoot_error"] == "RuntimeError" and log["chatwoot_errors"] == ["reply:RuntimeError"]


def test_escalation_whose_reply_fails_keeps_the_hand_off_note_too(settings, caplog):
    _, chat, log = run(settings, [REFUND], {"reply"}, caplog, text="I want a refund")
    (note,) = [c for _, c, private in chat.sent if private]
    assert note.startswith(REPLY_FAILED_NOTE) and "Bot hand-off" in note
    assert chat.handoffs == [7]


def test_a_failed_note_does_not_stop_the_hand_off(settings, caplog):
    _, chat, log = run(settings, [REFUND], {"note"}, caplog, text="I want a refund")
    assert chat.handoffs == [7]
    assert log["chatwoot_errors"] == ["note:RuntimeError"] and "fallback" not in log


def test_when_everything_fails_the_agent_logs_and_does_not_raise(settings, caplog):
    decision, chat, log = run(settings, [PRICING], {"reply", "note", "hand_off"}, caplog)
    assert decision.action == "answer"
    assert log["chatwoot_errors"] == ["reply:RuntimeError", "note:RuntimeError", "handoff:RuntimeError"]


@pytest.mark.parametrize("hits, text", [([PRICING], TEXT), ([REFUND], "I want a refund")])
def test_no_fallback_when_chatwoot_works(settings, caplog, hits, text):
    _, _, log = run(settings, hits, set(), caplog, text=text)
    assert "fallback" not in log and "chatwoot_error" not in log


def test_fallback_log_has_no_message_text(settings, caplog):
    _, _, log = run(settings, [PRICING], {"reply"}, caplog, text="my password is hunter2, how much is Pro?")
    assert "hunter2" not in json.dumps(log)
