"""Lab 8: a person decides a refund request through the /staff routes, with a key the agent never has."""
import secrets

import pytest
from fastapi.testclient import TestClient

from hefstai_bizapi.app import create_app
from conftest import KEY

STAFF = secrets.token_hex(16)
OPEN = {"invoice_id": "inv_2001", "reason": "Forgot to cancel"}
APPROVE = {"decision": "approved", "decided_by": "Felix", "note": "First payment, within 14 days."}


@pytest.fixture
def api():
    return TestClient(create_app(KEY, staff_key=STAFF), headers={"X-API-Key": KEY})


def staff(**extra):
    return {"X-API-Key": KEY, "X-Staff-Key": STAFF, **extra}


def test_staff_routes_do_not_exist_without_a_staff_key(client):
    assert client.get("/staff/refund-requests").status_code == 404
    assert client.post("/staff/refund-requests/ref_0001/decision", json=APPROVE).status_code == 404


def test_the_agent_key_alone_cannot_decide(api):
    created = api.post("/customers/cus_002/refund-requests", json=OPEN).json()
    assert api.post(f"/staff/refund-requests/{created['id']}/decision", json=APPROVE).status_code == 403
    wrong = {"X-Staff-Key": "x" * 32}
    assert api.post(f"/staff/refund-requests/{created['id']}/decision", json=APPROVE, headers=wrong).status_code == 403
    assert api.get("/customers/cus_002/refund-requests").json()[0]["status"] == "pending_approval"


def test_the_staff_key_alone_is_not_enough(api):
    bare = TestClient(api.app)
    assert bare.get("/staff/refund-requests", headers={"X-Staff-Key": STAFF}).status_code == 401


def test_a_person_approves_once_and_the_customer_view_shows_it(api):
    created = api.post("/customers/cus_002/refund-requests", json=OPEN).json()
    assert [r["id"] for r in api.get("/staff/refund-requests", headers=staff()).json()] == [created["id"]]
    r = api.post(f"/staff/refund-requests/{created['id']}/decision", json=APPROVE, headers=staff())
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "approved" and body["decision"]["by"] == "Felix" and body["requires_human_approval"]
    assert api.get("/customers/cus_002/refund-requests").json() == [body]
    assert api.get("/staff/refund-requests", headers=staff()).json() == []  # out of the queue
    again = {**APPROVE, "decision": "denied"}
    assert api.post(f"/staff/refund-requests/{created['id']}/decision", json=again, headers=staff()).status_code == 409
    assert api.get("/customers/cus_002/refund-requests").json()[0]["status"] == "approved"


def test_deny_and_unknown_request(api):
    created = api.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "x"}).json()
    deny = {"decision": "denied", "decided_by": "Felix", "note": "Renewal older than 7 days."}
    assert api.post(f"/staff/refund-requests/{created['id']}/decision", json=deny, headers=staff()).json()["status"] == "denied"
    assert api.post("/staff/refund-requests/ref_9999/decision", json=APPROVE, headers=staff()).status_code == 404


@pytest.mark.parametrize("body", [
    {"decision": "issued", "decided_by": "Felix"},
    {"decision": "approved", "decided_by": ""},
    {"decision": "approved", "decided_by": "<script>"},
    {"decision": "approved", "decided_by": "Felix", "note": "x" * 501},
])
def test_decision_input_validation(api, body):
    created = api.post("/customers/cus_002/refund-requests", json=OPEN).json()
    assert api.post(f"/staff/refund-requests/{created['id']}/decision", json=body, headers=staff()).status_code == 422


def test_request_id_is_validated(api):
    assert api.post("/staff/refund-requests/..%2Fetc/decision", json=APPROVE, headers=staff()).status_code in (404, 422)


def test_staff_key_must_be_strong_and_different(monkeypatch):
    with pytest.raises(SystemExit):
        create_app(KEY, staff_key="short")
    with pytest.raises(SystemExit):
        create_app(KEY, staff_key=KEY)
    monkeypatch.setenv("BIZAPI_STAFF_KEY", STAFF)
    assert TestClient(create_app(KEY)).get("/staff/refund-requests", headers=staff()).status_code == 200


def test_a_decision_survives_a_restart(tmp_path):
    db = str(tmp_path / "bizapi.sqlite3")
    first = TestClient(create_app(KEY, db_path=db, staff_key=STAFF), headers={"X-API-Key": KEY})
    created = first.post("/customers/cus_002/refund-requests", json=OPEN).json()
    first.post(f"/staff/refund-requests/{created['id']}/decision", json=APPROVE, headers=staff())
    second = TestClient(create_app(KEY, db_path=db, staff_key=STAFF), headers={"X-API-Key": KEY})
    assert second.get("/customers/cus_002/refund-requests").json()[0]["status"] == "approved"


def test_an_old_database_without_the_decisions_table_still_opens(tmp_path):
    import sqlite3

    from hefstai_bizapi.store import SCHEMA
    db = tmp_path / "lab7.sqlite3"
    con = sqlite3.connect(db)
    con.execute(SCHEMA)
    con.execute("INSERT INTO refund_requests (customer_id, invoice_id, amount_eur, reason, status, high_value, created)"
                " VALUES ('cus_002', 'inv_2001', 9.0, 'x', 'pending_approval', 0, '2026-12-09T10:00:00+00:00')")
    con.commit()
    con.close()
    api = TestClient(create_app(KEY, db_path=str(db), staff_key=STAFF), headers={"X-API-Key": KEY})
    assert api.get("/customers/cus_002/refund-requests").json()[0]["status"] == "pending_approval"
    assert api.post("/staff/refund-requests/ref_0001/decision", json=APPROVE, headers=staff()).status_code == 200


def test_staff_command_line_through_the_api(api, monkeypatch, capsys):
    """The CLI sends the same requests as a person would; here the opener routes them to the test client."""
    import io
    import json as _json
    import urllib.error

    from hefstai_bizapi import staff as cli

    monkeypatch.setenv("BIZAPI_KEY", KEY)
    monkeypatch.setenv("BIZAPI_STAFF_KEY", STAFF)
    created = api.post("/customers/cus_002/refund-requests", json=OPEN).json()

    def opener(req, timeout):
        path = req.full_url.removeprefix(cli.BASE)
        r = api.request(req.get_method(), path, content=req.data, headers=dict(req.header_items()))
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "", {}, None)
        return io.BytesIO(_json.dumps(r.json()).encode())

    assert cli.main(["pending"], opener=opener) == 0
    out = capsys.readouterr().out
    assert created["id"] in out and "EUR 9.00" in out and "Forgot to cancel" not in out  # no customer text
    assert cli.main(["approve", created["id"], "--by", "Felix", "--note", "ok"], opener=opener) == 0
    assert "approved by Felix" in capsys.readouterr().out
    assert cli.main(["deny", created["id"], "--by", "Felix"], opener=opener) == 1  # already decided: 409


def test_staff_command_line_needs_the_staff_key(monkeypatch, capsys):
    from hefstai_bizapi import staff as cli
    monkeypatch.delenv("BIZAPI_STAFF_KEY", raising=False)
    assert cli.main(["pending"]) == 2
