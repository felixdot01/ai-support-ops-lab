import asyncio
import json
import logging
from dataclasses import replace

import httpx2
import pytest
from conftest import CREDITS, PRICING, REFUND, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result

from hefstai_agent.assist import build_note, customer_lines, fetch_customer
from hefstai_agent.service import IncomingMessage, SupportAgent

ACCOUNT = {"id": "cus_001", "name": "Ana Souza", "email": "ana@example.test", "status": "active", "language": "pt"}
PLAN = {"plan": "pro", "plan_name": "Pro", "seats": 3, "billing_period": "monthly", "price_per_user_eur": 19,
        "renewal_date": "2026-12-20"}
USAGE = {"credits_used": 4200, "credits_allowance": 15000, "credits_remaining": 10800, "over_limit": False}
INVOICES = [{"id": f"inv_{n}", "customer_id": "cus_001", "amount_eur": 57.0, "issued": f"2026-1{n}-01", "status": "paid",
             "description": "Pro"} for n in range(1, 6)]
INCIDENTS = [{"id": "inc_01", "title": "Slow document generation", "status": "investigating"}]


class FakeBiz:
    def __init__(self, fail=(), delay=0.0):
        self.fail, self.delay, self.calls = set(fail), delay, []

    async def _call(self, name, value):
        self.calls.append(name)
        if self.delay:
            await asyncio.sleep(self.delay)
        if name in self.fail:
            raise httpx2.HTTPStatusError("x", request=httpx2.Request("GET", "http://b.test"), response=httpx2.Response(500))
        return value

    async def account(self, cid): return await self._call("account", ACCOUNT)
    async def plan(self, cid): return await self._call("plan", PLAN)
    async def usage(self, cid): return await self._call("usage", USAGE)
    async def invoices(self, cid): return await self._call("invoices", INVOICES)
    async def incidents(self, status=None): return await self._call("incidents", INCIDENTS)
    async def create_refund_request(self, *a): raise AssertionError("assist must never open a refund request")


def test_customer_snapshot_is_compact_and_has_no_email():
    c = asyncio.run(fetch_customer(FakeBiz(), "cus_001"))
    assert len(c["invoices"]) == 3
    text = "\n".join(customer_lines(c))
    assert "Ana Souza (cus_001), plan Pro, 3 seat(s), monthly, renews 2026-12-20" in text
    assert "4200 of 15000 used" in text and "Slow document generation" in text
    assert "ana@example.test" not in text and "ana@example.test" not in json.dumps(c)


@pytest.mark.parametrize("fail", [("account",), ("plan", "usage"), ("invoices", "incidents")])
def test_a_failed_lookup_leaves_that_part_out(fail):
    c = asyncio.run(fetch_customer(FakeBiz(fail=fail), "cus_001"))
    assert c is not None and "\n".join(customer_lines(c)).startswith("Customer:")


def test_all_lookups_failing_or_slow_gives_no_snapshot(monkeypatch):
    assert asyncio.run(fetch_customer(FakeBiz(fail=("account", "plan", "usage", "invoices")), "cus_001")) is None
    monkeypatch.setattr("hefstai_agent.assist.CUSTOMER_TIMEOUT", 0.05)
    assert asyncio.run(fetch_customer(FakeBiz(delay=0.5), "cus_001")) is None


def test_note_layout_and_trimming():
    note = build_note("not_verified", "Asks about Pro.", "x" * 400, ["Plans > Overview"], None, "Pro costs 19.", "unsent")
    lines = note.split("\n")
    assert lines[0] == "Bot hand-off. Reason: not verified."
    assert lines[1] == "Summary: Asks about Pro."
    assert lines[2].endswith("...") and len(lines[2]) < 400
    assert "Help-center sections: Plans > Overview" in note and "Suggested reply (unsent):\nPro costs 19." in note
    assert "Suggested reply" not in build_note("low_confidence", "", "hi", [])


def make(settings, hits, result, biz=None, verifier=None, triage=None):
    settings = replace(settings, graph_enabled=True, triage_enabled=triage is not None)
    chat = FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: hits, FakeAnswerer(result), chat,
                         FakeTriager(triage) if triage else None, verifier=verifier or FakeVerifier(), bizapi=biz)
    return agent, chat


def run(agent, text="How much is Pro?", customer_id="cus_001"):
    return asyncio.run(agent.handle(IncomingMessage(7, 100, text, customer_id)))


def test_failed_fact_check_note_has_customer_data_cited_articles_and_the_failed_draft(settings):
    agent, chat = make(settings, [PRICING, CREDITS], answer(), FakeBiz(), FakeVerifier("unsupported", ["a free trial"]))
    assert run(agent).reason == "not_verified"
    note = chat.sent[1][1]
    assert "Customer: Ana Souza (cus_001), plan Pro" in note
    assert "Help-center sections: Plans and pricing > Plan overview" in note
    assert "FAILED the fact check" in note and "The Pro plan costs EUR 19" in note and "a free trial" in note
    assert chat.sent[1][2] is True and "EUR 19" not in chat.sent[0][1]  # the customer never sees the draft


def test_complaint_note_carries_the_unsent_draft(settings):
    agent, chat = make(settings, [PRICING], answer(is_complaint=True, handoff_summary="Unhappy with limits."), FakeBiz())
    run(agent)
    note = chat.sent[1][1]
    assert "Summary: Unhappy with limits." in note and "not checked, verify before using" in note


def test_early_escalation_has_no_draft_but_still_has_customer_data(settings):
    agent, chat = make(settings, [PRICING], answer(), FakeBiz(), triage=triage_result(category="privacy_data", team="account"))
    assert run(agent).reason == "security_or_legal"
    note = chat.sent[1][1]
    assert "Customer: Ana Souza" in note and "Suggested reply" not in note


def test_no_lookup_without_a_customer_id_or_client(settings):
    biz = FakeBiz()
    agent, chat = make(settings, [REFUND], answer(), biz)
    run(agent, "refund?", customer_id=None)
    assert biz.calls == [] and "Customer:" not in chat.sent[1][1]
    agent2, chat2 = make(settings, [REFUND], answer(), None)
    run(agent2, "refund?")
    assert "Customer:" not in chat2.sent[1][1] and chat2.handoffs == [7]


@pytest.mark.parametrize("settings_over,text", [
    (dict(daily_budget_usd=0.0), "How much is Pro?"), (dict(), ""),
])
def test_cheap_early_stops_do_not_call_the_business_api(settings, settings_over, text):
    biz = FakeBiz()
    agent, _ = make(replace(settings, **settings_over), [PRICING], answer(), biz)
    run(agent, text)
    assert biz.calls == []


def test_rate_limited_sender_does_not_trigger_lookups(settings):
    biz = FakeBiz()
    agent, _ = make(replace(settings, max_replies_per_conversation_per_hour=1), [PRICING], answer(), biz)
    run(agent)
    biz.calls.clear()
    assert run(agent).reason == "rate_limited" and biz.calls == []


def test_lookup_failure_never_blocks_the_hand_off(settings):
    agent, chat = make(settings, [REFUND], answer(), FakeBiz(fail=("account", "plan", "usage", "invoices")))
    assert run(agent, "refund?").action == "escalate" and chat.handoffs == [7]


def test_logs_record_what_the_assist_had_but_not_its_content(settings, caplog):
    agent, _ = make(settings, [PRICING], answer(), FakeBiz(), FakeVerifier("unsupported", ["a free trial"]))
    with caplog.at_level(logging.INFO, logger="hefstai_agent"):
        run(agent)
    line = json.loads(caplog.records[-1].getMessage())
    assert line["assist"] == {"customer": True, "draft": True}
    assert "Ana" not in caplog.text and "free trial" not in caplog.text and "EUR 19" not in caplog.text
