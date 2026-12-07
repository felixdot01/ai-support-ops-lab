import hashlib
import hmac
import json
import time

from conftest import PRICING, FakeAnswerer, FakeChatwoot, answer
from fastapi.testclient import TestClient

from hefstai_agent.app import create_app
from hefstai_agent.service import SupportAgent

EVENT = {"event": "message_created", "id": 1, "content": "How much is Pro?", "message_type": "incoming",
         "private": False, "conversation": {"id": 3, "status": "pending"}}


def signed(body: bytes, secret="test-secret", ts=None):
    ts = str(int(time.time())) if ts is None else ts
    sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"X-Chatwoot-Timestamp": ts, "X-Chatwoot-Signature": f"sha256={sig}", "Content-Type": "application/json"}


def client(settings):
    chat = FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: [PRICING], FakeAnswerer(answer()), chat)
    return TestClient(create_app(agent)), chat


def test_signed_message_is_accepted_and_answered(settings):
    tc, chat = client(settings)
    with tc:
        body = json.dumps(EVENT).encode()
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body)).status_code == 202
        for _ in range(50):
            if chat.sent:
                break
            time.sleep(0.02)
    assert chat.sent and chat.sent[0][1].endswith("Source: Plans and pricing")


def test_bad_or_missing_signature_is_rejected(settings):
    tc, chat = client(settings)
    with tc:
        body = json.dumps(EVENT).encode()
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body, secret="wrong")).status_code == 401
        assert tc.post("/hooks/chatwoot", content=body, headers={"Content-Type": "application/json"}).status_code == 401
        old = str(int(time.time()) - 3600)
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body, ts=old)).status_code == 401
    assert chat.sent == []


def test_oversized_body_is_rejected(settings):
    tc, _ = client(settings)
    with tc:
        body = json.dumps({**EVENT, "content": "x" * 70000}).encode()
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body)).status_code == 413


def test_duplicate_and_ignored_events_return_204(settings):
    tc, _ = client(settings)
    with tc:
        body = json.dumps(EVENT).encode()
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body)).status_code == 202
        assert tc.post("/hooks/chatwoot", content=body, headers=signed(body)).status_code == 204
        other = json.dumps({**EVENT, "id": 2, "message_type": "outgoing"}).encode()
        assert tc.post("/hooks/chatwoot", content=other, headers=signed(other)).status_code == 204


def test_no_docs_endpoints(settings):
    tc, _ = client(settings)
    with tc:
        assert tc.get("/docs").status_code == 404
        assert tc.get("/openapi.json").status_code == 404


def test_warm_up_explains_a_missing_keyword_index():
    import pytest

    from hefstai_agent.app import warm_up

    def no_tsv(q, k):
        raise RuntimeError('column "tsv" does not exist')

    with pytest.raises(SystemExit, match="hefstai_rag.ingest"):
        warm_up(no_tsv, graph_enabled=True)
    with pytest.raises(RuntimeError):  # the linear flow never uses the column: the error is not rewritten
        warm_up(no_tsv, graph_enabled=False)
    warm_up(lambda q, k: [], graph_enabled=True)
