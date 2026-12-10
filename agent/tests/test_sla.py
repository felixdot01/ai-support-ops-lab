"""Lab 9 SLA per plan: due times in support hours, and the checker that warns before a breach."""
import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx2
import pytest

from hefstai_agent.chatwoot import ChatwootClient
from hefstai_agent.events import EventStore
from hefstai_agent.sla import business_seconds, cet_offset, due, elapsed_fraction, status, to_cet
from hefstai_agent.sla_check import alert_for, plan_of, run_once

UTC = timezone.utc


def cet(y, mo, d, h, mi=0):
    """A Central European local time, as an aware UTC datetime."""
    naive = datetime(y, mo, d, h, mi)
    guess = naive.replace(tzinfo=UTC)
    return (naive - cet_offset(guess)).replace(tzinfo=UTC)


@pytest.mark.parametrize("moment, hours", [
    (datetime(2026, 1, 15, 12, tzinfo=UTC), 1), (datetime(2026, 7, 15, 12, tzinfo=UTC), 2),
    (datetime(2026, 3, 29, 0, 59, tzinfo=UTC), 1), (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), 2),
    (datetime(2026, 10, 25, 0, 59, tzinfo=UTC), 2), (datetime(2026, 10, 25, 1, 0, tzinfo=UTC), 1),
])
def test_central_european_time_follows_the_eu_summer_time_rule(moment, hours):
    assert cet_offset(moment) == timedelta(hours=hours)


def test_free_and_starter_count_clock_hours_including_weekends():
    start = cet(2026, 12, 11, 17)  # Friday
    assert due(start, "free") == start + timedelta(hours=72)
    assert due(start, "starter") == start + timedelta(hours=48)
    assert status(start, start + timedelta(hours=57), "free") == "ok"
    assert status(start, start + timedelta(hours=58), "free") == "warning"  # 80% of 72 h is 57.6 h
    assert status(start, start + timedelta(hours=72), "free") == "breach"


def test_business_plan_counts_only_support_hours_over_the_weekend():
    start = cet(2026, 12, 11, 17)  # Friday 17:00: one support hour left that day
    assert to_cet(due(start, "business")) == datetime(2026, 12, 14, 11)  # Monday 11:00
    monday_9 = cet(2026, 12, 14, 9)
    assert business_seconds(start, monday_9) == 2 * 3600
    assert status(start, monday_9, "business") == "ok"  # 50%
    assert status(start, cet(2026, 12, 14, 10, 12), "business") == "warning"  # 80%
    assert status(start, cet(2026, 12, 14, 11), "business") == "breach"


def test_pro_plan_spans_several_support_days():
    start = cet(2026, 12, 7, 9)  # Monday 09:00: 9 h, then Tuesday 10 h, then 5 h on Wednesday
    assert to_cet(due(start, "pro")) == datetime(2026, 12, 9, 13)


def test_a_message_outside_support_hours_starts_at_the_next_opening():
    saturday = cet(2026, 12, 12, 10)
    assert to_cet(due(saturday, "business")) == datetime(2026, 12, 14, 12)
    night = cet(2026, 12, 15, 22)  # Tuesday night
    assert to_cet(due(night, "business")) == datetime(2026, 12, 16, 12)
    assert elapsed_fraction(night, cet(2026, 12, 16, 7, 59), "business") == 0


def test_support_hours_follow_summer_time():
    start = cet(2026, 7, 6, 8)  # Monday 08:00 CEST is 06:00 UTC
    assert start == datetime(2026, 7, 6, 6, tzinfo=UTC)
    assert due(start, "business") == datetime(2026, 7, 6, 10, tzinfo=UTC)


def conv(cid=1, waiting=None, labels=()):
    return {"id": cid, "waiting_since": waiting, "labels": list(labels)}


def ts(moment):
    return int(moment.timestamp())


def test_plan_comes_from_the_label_or_the_default():
    assert plan_of(["team-billing", "plan-business"], "free") == "business"
    assert plan_of(["plan-gold", "planpro"], "free") == "free"


def test_alert_kinds_and_once_per_conversation():
    start = cet(2026, 12, 14, 9)  # Monday
    now = cet(2026, 12, 14, 12, 30)  # 3.5 of 4 business hours
    a = alert_for(conv(5, ts(start), ["plan-business"]), now, "free")
    assert a.kind == "sla_warning" and a.plan == "business" and "87%" in a.note and "Mon 14 Dec 13:00 CET" in a.note
    assert alert_for(conv(5, ts(start), ["plan-business", "sla-warning"]), now, "free") is None
    late = cet(2026, 12, 14, 13, 1)
    b = alert_for(conv(5, ts(start), ["plan-business", "sla-warning"]), late, "free")
    assert b.kind == "sla_breach" and "breached" in b.note
    assert alert_for(conv(5, ts(start), ["plan-business", "sla-breached"]), late, "free") is None
    assert alert_for(conv(5, ts(start)), now, "free") is None  # Free: 3.5 of 72 hours


@pytest.mark.parametrize("c", [conv(1, None), conv(1, 0), {"id": "1", "waiting_since": 1}, {"waiting_since": 5}])
def test_conversations_not_waiting_are_skipped(c):
    assert alert_for(c, datetime.now(UTC), "free") is None


class FakeChatwoot:
    """Open conversations with their labels; alerts change the labels, as Chatwoot would."""

    def __init__(self, conversations, fail=()):
        self.conversations, self.fail, self.calls = conversations, set(fail), []

    async def open_conversations(self, page):
        return self.conversations[(page - 1) * 25: page * 25]

    def _find(self, cid):
        return next(c for c in self.conversations if c["id"] == cid)

    async def add_labels(self, cid, labels):
        self.calls.append(("labels", cid, labels))
        if "labels" in self.fail:
            raise RuntimeError("labels failed")
        self._find(cid)["labels"] = sorted(set(self._find(cid)["labels"]) | set(labels))

    async def set_priority(self, cid, priority):
        self.calls.append(("priority", cid, priority))

    async def send_message(self, cid, content, private=False):
        self.calls.append(("note", cid, private, content))


def test_checker_warns_once_and_records_events(tmp_path):
    now = cet(2026, 12, 14, 12, 30)
    start = ts(cet(2026, 12, 14, 9))
    convs = [conv(i, start, ["plan-business"]) for i in range(1, 30)]  # two pages
    convs += [conv(100, ts(now - timedelta(hours=80))), conv(101, None)]
    chat = FakeChatwoot(convs)
    store = EventStore(tmp_path / "events.sqlite3")
    counts = asyncio.run(run_once(chat, store, now=now))
    assert counts == {"open": 31, "sla_warning": 29, "sla_breach": 1, "errors": 0}
    assert ("priority", 1, "urgent") in chat.calls
    notes = [c for c in chat.calls if c[0] == "note"]
    assert all(c[2] is True for c in notes)  # private notes only
    again = asyncio.run(run_once(chat, store, now=now))
    assert again["sla_warning"] == again["sla_breach"] == 0
    db = sqlite3.connect(tmp_path / "events.sqlite3")
    assert dict(db.execute("SELECT kind, count(*) FROM events GROUP BY kind").fetchall()) == {
        "sla_warning": 29, "sla_breach": 1}
    assert db.execute("SELECT plan FROM events WHERE conversation_id = 100").fetchone() == ("free",)


def test_a_failed_label_is_retried_on_the_next_run_and_not_recorded(tmp_path):
    now = cet(2026, 12, 14, 12, 30)
    chat = FakeChatwoot([conv(1, ts(cet(2026, 12, 14, 9)), ["plan-business"])], fail={"labels"})
    store = EventStore(tmp_path / "events.sqlite3")
    assert asyncio.run(run_once(chat, store, now=now))["errors"] == 1
    assert not store.has(1, "sla_warning")
    chat.fail.clear()
    asyncio.run(run_once(chat, store, now=now))
    assert store.has(1, "sla_warning")


def test_open_conversations_reads_chatwoot_pages():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        payload = [{"id": 9, "waiting_since": 1765000000, "labels": ["plan-pro"]}] if "page=1" in str(request.url) else []
        return httpx2.Response(200, json={"data": {"meta": {}, "payload": payload}})

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    client = ChatwootClient("http://chatwoot.test", 1, "tok", http=http)
    assert asyncio.run(client.open_conversations(1))[0]["id"] == 9
    assert asyncio.run(client.open_conversations(2)) == []
    assert seen[0] == "http://chatwoot.test/api/v1/accounts/1/conversations?status=open&assignee_type=all&page=1"


def test_main_needs_its_settings(monkeypatch, capsys):
    from hefstai_agent import sla_check
    for name in ("SLA_CHATWOOT_TOKEN", "CHATWOOT_BOT_TOKEN", "CHATWOOT_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert sla_check.main() == 2
    monkeypatch.setenv("CHATWOOT_BOT_TOKEN", "tok")
    monkeypatch.setenv("CHATWOOT_ACCOUNT_ID", "1")
    monkeypatch.setenv("SLA_DEFAULT_PLAN", "gold")
    assert sla_check.main() == 2
    assert "gold" not in json.dumps(capsys.readouterr().out)
