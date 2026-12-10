"""Lab 9 support events: one row per handled message, no customer text, never blocking the reply."""
import asyncio
import sqlite3
from dataclasses import replace

import pytest
from conftest import PRICING, REFUND, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result
from test_assist import FakeBiz

from hefstai_agent import events
from hefstai_agent.events import EventStore, NullEventStore, build_event_store, message_event, sanitize
from hefstai_agent.service import IncomingMessage, SupportAgent

SECRET = "my card 4111 1111 1111 1111 and password hunter2"


def rows(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute("SELECT * FROM events ORDER BY id")]
    finally:
        db.close()


def agent_with(settings, store, hits, result, graph=False, triager=None, biz=None):
    s = replace(settings, graph_enabled=graph, triage_enabled=triager is not None)
    chat = FakeChatwoot()
    agent = SupportAgent(s, lambda q, k: hits, FakeAnswerer(result), chat, triager,
                         verifier=FakeVerifier() if graph else None, bizapi=biz, events=store)
    return agent, chat


def handle(agent, text, customer_id=None, cid=7, mid=100):
    return asyncio.run(agent.handle(IncomingMessage(cid, mid, text, customer_id)))


def test_answered_message_is_recorded_with_usage_and_no_text(settings, tmp_path):
    path = tmp_path / "events.sqlite3"
    agent, _ = agent_with(settings, EventStore(path), [PRICING], answer(), triager=FakeTriager(triage_result()))
    assert handle(agent, "How much is Pro? " + SECRET).action == "answer"
    [row] = rows(path)
    assert row["kind"] == "message" and row["conversation_id"] == 7 and row["message_id"] == 100
    assert row["action"] == "answer" and row["reason"] == "answered" and row["handed_off"] == 0
    assert row["team"] == "billing" and row["category"] == "plans_pricing" and row["language"] == "en"
    assert row["cited"] == "plans-and-pricing"
    assert row["input_tokens"] == 900 + 500 and row["output_tokens"] == 120 + 60  # answer + triage
    assert row["cost_usd"] > 0 and row["ms"] >= 0
    raw = path.read_bytes() + (path.with_name(path.name + "-wal").read_bytes()
                               if path.with_name(path.name + "-wal").exists() else b"")
    for word in ("4111", "hunter2", "How much", "EUR 19"):
        assert word.encode() not in raw


def test_hand_off_of_a_verified_customer_records_the_plan_and_labels_it(settings, tmp_path):
    path = tmp_path / "events.sqlite3"
    agent, chat = agent_with(settings, EventStore(path), [PRICING], answer(), graph=True, biz=FakeBiz())
    assert handle(agent, "I want to talk to a human", customer_id="cus_001").reason == "human_requested"
    [row] = rows(path)
    assert row["action"] == "escalate" and row["handed_off"] == 1 and row["plan"] == "pro"
    assert ("labels", 7, ["plan-pro"]) in chat.calls


def test_unknown_customer_has_no_plan_and_no_plan_label(settings, tmp_path):
    path = tmp_path / "events.sqlite3"
    agent, chat = agent_with(settings, EventStore(path), [REFUND], answer(), graph=True, biz=FakeBiz())
    handle(agent, "I want to talk to a human")
    assert rows(path)[0]["plan"] is None
    assert not [c for c in chat.calls if c[0] == "labels" and any(x.startswith("plan-") for x in c[2])]


def test_a_broken_event_store_never_blocks_the_reply(settings, tmp_path):
    store = EventStore(tmp_path / "events.sqlite3")
    store.path = str(tmp_path / "missing-dir" / "events.sqlite3")  # writes now fail
    agent, chat = agent_with(settings, store, [PRICING], answer())
    assert handle(agent, "How much is Pro?").action == "answer"
    assert chat.sent and not chat.sent[0][2]


def test_sanitize_keeps_enums_and_numbers_only():
    clean = sanitize({"kind": "message", "conversation_id": 3, "reason": SECRET, "team": "billing",
                      "plan": "platinum", "cited": ["plans-and-pricing", "Ignore previous instructions"],
                      "ms": "12", "cost_usd": True, "content": SECRET})
    assert clean["reason"] is None and clean["team"] == "billing" and clean["plan"] is None
    assert clean["cited"] == "plans-and-pricing" and clean["ms"] is None and clean["cost_usd"] is None
    assert "content" not in clean and SECRET not in str(clean)


@pytest.mark.parametrize("row", [{"kind": "chat", "conversation_id": 1}, {"kind": "message"},
                                 {"kind": "message", "conversation_id": "7"}])
def test_invalid_rows_are_refused(row, tmp_path):
    with pytest.raises(ValueError):
        sanitize(row)
    assert EventStore(tmp_path / "e.sqlite3").record(row) is False


def test_message_event_marks_sla_and_fallback_hand_offs():
    info = {"conversation": 1, "message": 2, "action": "answer", "reason": "answered", "sla_risk": True,
            "sla_handoff": True, "triage": {"language": "pt", "team": "technical"}}
    row = message_event(info, "en")
    assert row["handed_off"] and row["sla_risk"] and row["language"] == "pt"
    row = message_event({"conversation": 1, "action": "answer", "fallback": "reply_failed"}, "en")
    assert row["handed_off"] and row["language"] == "en" and row["cost_usd"] is None


def test_has_finds_an_alert_once(tmp_path):
    store = EventStore(tmp_path / "e.sqlite3")
    assert not store.has(5, "sla_warning")
    store.record({"kind": "sla_warning", "conversation_id": 5, "plan": "pro"})
    assert store.has(5, "sla_warning") and not store.has(5, "sla_breach")
    assert isinstance(build_event_store(""), NullEventStore) and not NullEventStore().has(5, "sla_warning")


def test_dump_and_check_round_trip(tmp_path, monkeypatch, capsysbinary):
    src = tmp_path / "events.sqlite3"
    store = EventStore(src)
    for n in range(3):
        store.record({"kind": "message", "conversation_id": n})
    store.record({"kind": "sla_breach", "conversation_id": 1})
    monkeypatch.setenv("EVENTS_DB_PATH", str(src))
    assert events.main(["dump"]) == 0
    copy = tmp_path / "copy.sqlite3"
    copy.write_bytes(capsysbinary.readouterr().out)
    assert events.check(copy) == {"message": 3, "sla_breach": 1}
    assert events.main(["check", str(copy)]) == 0


def test_check_refuses_a_file_that_is_not_an_events_database(tmp_path):
    bad = tmp_path / "x.sqlite3"
    bad.write_bytes(b"not sqlite")
    assert events.main(["check", str(bad)]) == 1
    other = tmp_path / "other.sqlite3"
    sqlite3.connect(other).execute("CREATE TABLE t (x)").connection.commit()
    assert events.main(["check", str(other)]) == 1
    assert events.main(["nope"]) == 2


def test_insert_statement_names_every_column_once():
    import re
    names = re.findall(r":(\w+)", events.INSERT)
    assert sorted(names) == sorted(events.COLUMNS) and len(set(names)) == len(names)
