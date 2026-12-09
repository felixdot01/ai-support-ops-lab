"""What survives a restart of the agent (Lab 7).

`docker compose restart agent` or a deploy sends SIGTERM; uvicorn stops taking requests, then the app drains its
queue. The tests below prove the drain and pin down the documented limits: everything else the agent keeps
lives in memory and starts empty in the new process.
"""
import asyncio
import hashlib
import hmac
import json
import time

from conftest import PRICING, FakeAnswerer, FakeChatwoot, answer
from fastapi.testclient import TestClient

from hefstai_agent.app import create_app, drain
from hefstai_agent.service import SupportAgent


def signed(body: bytes, secret="test-secret"):
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"X-Chatwoot-Timestamp": ts, "X-Chatwoot-Signature": f"sha256={sig}", "Content-Type": "application/json"}


def event(message_id, conversation_id=3):
    return json.dumps({"event": "message_created", "id": message_id, "content": "How much is Pro?",
                       "message_type": "incoming", "private": False,
                       "conversation": {"id": conversation_id, "status": "pending"}}).encode()


class SlowAnswerer(FakeAnswerer):
    def __init__(self, seconds):
        super().__init__(answer())
        self.seconds = seconds

    async def answer(self, question, hits):
        await asyncio.sleep(self.seconds)
        return await super().answer(question, hits)


def process(settings, answerer=None, chat=None):
    chat = chat or FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: [PRICING], answerer or FakeAnswerer(answer()), chat)
    return TestClient(create_app(agent)), chat, agent


def replies(chat):
    return [s for s in chat.sent if not s[2]]


def test_queued_messages_are_finished_before_the_process_stops(settings, caplog):
    tc, chat, _ = process(settings, SlowAnswerer(0.2))
    with caplog.at_level("INFO", logger="hefstai_agent"), tc:  # leaving the block = SIGTERM
        for i in range(1, 4):
            assert tc.post("/hooks/chatwoot", content=event(i, conversation_id=i),
                           headers=signed(event(i, conversation_id=i))).status_code == 202
    assert len(replies(chat)) == 3
    assert {"shutdown": "drained", "pending": 3, "left": 0} in [json.loads(r.getMessage()) for r in caplog.records
                                                                  if "shutdown" in r.getMessage()]


def test_drain_gives_up_after_the_limit_and_reports_what_is_lost(caplog):
    async def scenario():
        queue = asyncio.Queue()
        for i in range(3):
            queue.put_nowait(i)  # no worker: nothing will finish
        with caplog.at_level("INFO", logger="hefstai_agent"):
            return await drain(queue, queue.qsize, 0.05)

    assert asyncio.run(scenario()) == 3
    assert json.loads(caplog.records[-1].getMessage()) == {"shutdown": "timeout", "pending": 3, "left": 3}


def test_empty_queue_stops_at_once(caplog):
    async def scenario():
        started = time.monotonic()
        left = await drain(asyncio.Queue(), lambda: 0, 5.0)
        return left, time.monotonic() - started

    left, took = asyncio.run(scenario())
    assert left == 0 and took < 0.5


# --- documented limits: in-memory state starts empty after a restart ---------------------------------------------

def test_limit_a_retried_delivery_after_a_restart_is_answered_again(settings):
    """Duplicate detection (SeenKeys) is in memory. If Chatwoot redelivers a message after a restart, the new
    process answers it a second time. Accepted for the lab: Chatwoot only retries on 429 and 5xx, which the
    agent returns before it queues anything, so a redelivery after a 202 should be rare."""
    chat = FakeChatwoot()
    first, _, _ = process(settings, chat=chat)
    with first:
        assert first.post("/hooks/chatwoot", content=event(1), headers=signed(event(1))).status_code == 202
        assert first.post("/hooks/chatwoot", content=event(1), headers=signed(event(1))).status_code == 204
    second, _, _ = process(settings, chat=chat)  # restart: same Chatwoot, new process
    with second:
        assert second.post("/hooks/chatwoot", content=event(1), headers=signed(event(1))).status_code == 202
    assert len(replies(chat)) == 2


def test_limit_rate_limits_and_daily_budget_reset_on_restart(settings):
    """Per-conversation and global reply limits and the daily spend live in memory (limits.py). A restart gives
    a fresh allowance. The hard stop is the monthly limit in the Anthropic Console, which survives anything."""
    _, _, before = process(settings)
    before.budget.spent = before.budget.budget  # today's budget used up
    for _ in range(settings.max_replies_per_conversation_per_hour):
        before.per_conversation.allow("conv:3")
    assert before.budget.exhausted() and not before.per_conversation.allow("conv:3")

    _, _, after = process(settings)
    assert not after.budget.exhausted() and after.per_conversation.allow("conv:3")
