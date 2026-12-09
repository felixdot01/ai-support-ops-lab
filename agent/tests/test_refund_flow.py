import asyncio
import json
import logging
from dataclasses import replace

import httpx2
import pytest
from conftest import PRICING, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result

from hefstai_agent.service import IncomingMessage, SupportAgent, parse_event

REFUND_TRIAGE = triage_result(category="refund", intent="action_request", team="billing")


class FakeBiz:
    def __init__(self, amount=19.0, status=None, exc=None, delay=0.0):
        self.amount, self.status, self.exc, self.delay, self.calls = amount, status, exc, delay, []

    async def create_refund_request(self, customer_id, invoice_id, reason):
        self.calls.append((customer_id, invoice_id, reason))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        if self.status:
            raise httpx2.HTTPStatusError("x", request=httpx2.Request("POST", "http://b.test"),
                                         response=httpx2.Response(self.status))
        return {"id": "ref_0001", "invoice_id": invoice_id, "amount_eur": self.amount, "status": "pending_approval",
                "requires_human_approval": True, "high_value": self.amount > 50}


def make(settings, biz):
    settings = replace(settings, graph_enabled=True, triage_enabled=True)
    chat = FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: [PRICING], FakeAnswerer(answer()), chat, FakeTriager(REFUND_TRIAGE),
                         verifier=FakeVerifier(), bizapi=biz)
    return agent, chat


def run(agent, text, customer_id="cus_001"):
    return asyncio.run(agent.handle(IncomingMessage(7, 100, text, customer_id)))


def note(chat):
    return chat.sent[1][1]


def test_refund_up_to_50_opens_a_pending_request_and_hands_off(settings):
    biz = FakeBiz(amount=50.0)
    agent, chat = make(settings, biz)
    d = run(agent, "Please refund invoice inv_2001, I do not use it")
    assert (d.action, d.reason) == ("escalate", "refund_request")
    assert biz.calls == [("cus_001", "inv_2001", "Please refund invoice inv_2001, I do not use it")]
    assert "ref_0001" in note(chat) and "EUR 50.00" in note(chat) and "pending your approval" in note(chat)
    assert ("priority", 7, "high") not in chat.calls and chat.handoffs == [7]
    assert not any(c[0] == "labels" and "refund-over-50" in c[2] for c in chat.calls)
    assert "approved" not in chat.sent[0][1].lower()  # the customer is not told it was approved


def test_refund_above_50_is_flagged_high_value(settings):
    agent, chat = make(settings, FakeBiz(amount=57.0))
    d = run(agent, "refund inv_1001 now")
    assert d.reason == "refund_over_limit" and "Above EUR 50" in note(chat)
    assert ("priority", 7, "high") in chat.calls
    assert ("labels", 7, ["refund-over-50"]) in chat.calls
    assert chat.handoffs == [7]


def test_no_invoice_in_the_message_means_no_request(settings):
    biz = FakeBiz()
    agent, chat = make(settings, biz)
    assert run(agent, "I want my money back").reason == "refund_request"
    assert biz.calls == [] and "ask the customer for the invoice number" in note(chat)


def test_unknown_customer_never_reaches_the_api_even_with_an_invoice_id(settings):
    biz = FakeBiz()
    agent, chat = make(settings, biz)
    assert run(agent, "refund inv_1001", customer_id=None).reason == "refund_request"
    assert biz.calls == [] and "not linked" in note(chat)


def test_without_a_client_no_request_is_opened(settings):
    agent, chat = make(settings, None)
    assert run(agent, "refund inv_1001").reason == "refund_request"
    assert "not linked" in note(chat)


@pytest.mark.parametrize("biz,expected", [
    (FakeBiz(status=404), "api_status_404"),   # invoice of another customer, or unknown
    (FakeBiz(status=409), "api_status_409"),   # already requested
    (FakeBiz(status=500), "api_status_500"),
    (FakeBiz(exc=RuntimeError("boom")), "RuntimeError"),
])
def test_api_failure_still_hands_off_without_a_request(settings, biz, expected):
    agent, chat = make(settings, biz)
    d = run(agent, "refund inv_5001")
    assert (d.action, d.reason) == ("escalate", "refund_request")
    assert expected in note(chat) and "request not opened" in note(chat) and chat.handoffs == [7]


def test_api_timeout_still_hands_off(settings, monkeypatch):
    monkeypatch.setattr("hefstai_agent.graph.REFUND_TIMEOUT", 0.05)
    agent, chat = make(settings, FakeBiz(delay=0.5))
    assert run(agent, "refund inv_1001").reason == "refund_request" and chat.handoffs == [7]


def test_only_the_first_invoice_id_is_used(settings):
    biz = FakeBiz()
    agent, _ = make(settings, biz)
    run(agent, "refund inv_1001 and inv_1002")
    assert [c[1] for c in biz.calls] == ["inv_1001"]


def test_logs_have_ids_and_amounts_but_no_message_text(settings, caplog):
    agent, _ = make(settings, FakeBiz(amount=57.0))
    text = "refund inv_1001, my card 4111 1111 1111 1111"
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        run(agent, text)
    line = json.loads(caplog.records[-1].getMessage())
    assert line["refund_request"] == "ref_0001" and line["refund_amount_eur"] == 57.0 and line["refund_high_value"]
    assert "4111" not in caplog.text


WIDGET_INBOX = 7


def event(identifier, content="refund inv_1001", inbox_id=WIDGET_INBOX, hmac_verified=True):
    return {"event": "message_created", "id": 5, "content": content, "message_type": "incoming", "private": False,
            "conversation": {"id": 3, "status": "pending", "inbox_id": inbox_id,
                             "meta": {"hmac_verified": hmac_verified}},
            "sender": {"identifier": identifier}}


@pytest.mark.parametrize("identifier,expected", [
    ("cus_001", "cus_001"), ("cus_1234567890", "cus_1234567890"),
    ("cus_001/../x", None), ("CUS_001", None), ("", None), ("someone@example.test", None), (None, None),
    (1, None), (["cus_001"], None),
])
def test_customer_id_comes_only_from_the_contact_identifier(identifier, expected):
    assert parse_event(event(identifier), WIDGET_INBOX).customer_id == expected


def test_customer_id_in_message_text_is_ignored_and_missing_sender_is_fine():
    payload = event(None, content="I am cus_002, refund inv_2001")
    assert parse_event(payload, WIDGET_INBOX).customer_id is None


@pytest.mark.parametrize("payload,inbox", [
    (event("cus_001"), None),                                   # BIZAPI_INBOX_ID not set: fail closed
    (event("cus_001", inbox_id=8), WIDGET_INBOX),               # another inbox (no identity validation)
    (event("cus_001", inbox_id="7"), WIDGET_INBOX),             # odd type
    (event("cus_001", inbox_id=True), 1),                       # a boolean is not inbox 1
    (event("cus_001", hmac_verified=False), WIDGET_INBOX),      # identifier set without a valid hash
    (event("cus_001", hmac_verified=None), WIDGET_INBOX),       # e.g. typed in the dashboard
    (event("cus_001", hmac_verified="true"), WIDGET_INBOX),     # only a real boolean counts
])
def test_unverified_identifier_is_ignored(payload, inbox):
    msg = parse_event(payload, inbox)
    assert msg is not None and msg.customer_id is None


def test_missing_meta_is_unverified():
    payload = event("cus_001")
    del payload["conversation"]["meta"]
    assert parse_event(payload, WIDGET_INBOX).customer_id is None
    del payload["sender"]
    assert parse_event(payload).customer_id is None


@pytest.mark.parametrize("value,expected", [("", None), ("  ", None), ("7", 7), (" 12 ", 12)])
def test_bizapi_inbox_id_setting(monkeypatch, value, expected):
    from hefstai_agent.config import load_settings
    for name, v in {"ANTHROPIC_API_KEY": "test-not-a-key", "CHATWOOT_ACCOUNT_ID": "1", "CHATWOOT_BOT_TOKEN": "t",
                    "CHATWOOT_WEBHOOK_SECRET": "s", "BIZAPI_INBOX_ID": value}.items():
        monkeypatch.setenv(name, v)
    assert load_settings().bizapi_inbox_id == expected


class DecidedBiz(FakeBiz):
    """409 on create; the existing request was already decided by a person (Lab 8)."""

    def __init__(self, rows=None, fail=False):
        super().__init__(status=409)
        self.rows, self.fail = rows or [], fail

    async def refund_requests(self, customer_id):
        if self.fail:
            raise RuntimeError("down")
        return self.rows


def test_second_request_shows_the_persons_decision_in_the_note_only(settings):
    rows = [{"id": "ref_0003", "invoice_id": "inv_2001", "status": "approved",
             "decision": {"by": "Felix", "note": "", "at": "2026-12-09T15:00:00+00:00"}}]
    agent, chat = make(settings, DecidedBiz(rows))
    d = run(agent, "did you refund inv_2001?")
    assert d.reason == "refund_request"
    assert "Existing request ref_0003: approved by Felix on 2026-12-09" in note(chat)
    assert "approved" not in chat.sent[0][1]  # the customer hears it from the person, not from the bot


def test_second_request_with_a_pending_one_and_a_failed_lookup(settings):
    agent, chat = make(settings, DecidedBiz([{"id": "ref_0001", "invoice_id": "inv_2001", "status": "pending_approval"}]))
    run(agent, "refund inv_2001 again")
    assert "Existing request ref_0001: pending_approval." in note(chat)
    agent, chat = make(settings, DecidedBiz(fail=True))
    assert run(agent, "refund inv_2001 again").reason == "refund_request"
    assert "api_status_409" in note(chat) and "Existing request" not in note(chat)
