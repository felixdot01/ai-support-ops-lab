import pytest
from fastapi.testclient import TestClient

from hefstai_bizapi.app import create_app
from conftest import KEY


def test_requires_api_key():
    anon = TestClient(create_app(KEY))
    assert anon.get("/incidents").status_code == 401
    assert anon.get("/incidents", headers={"X-API-Key": "wrong"}).status_code == 401


def test_refuses_to_start_without_a_strong_key(monkeypatch):
    monkeypatch.delenv("BIZAPI_KEY", raising=False)
    with pytest.raises(SystemExit):
        create_app()
    with pytest.raises(SystemExit):
        create_app("short")


def test_no_docs_endpoints(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_account_plan_usage(client):
    assert client.get("/customers/cus_001/account").json()["language"] == "pt"
    plan = client.get("/customers/cus_001/plan").json()
    assert (plan["plan"], plan["seats"], plan["price_per_user_eur"]) == ("pro", 3, 19)
    usage = client.get("/customers/cus_001/usage").json()
    assert usage["credits_allowance"] == 15000 and usage["credits_remaining"] == 10800 and not usage["over_limit"]
    assert client.get("/customers/cus_004/usage").json()["over_limit"] is True


def test_unknown_customer_404(client):
    for suffix in ("account", "plan", "usage", "invoices", "refund-requests"):
        assert client.get(f"/customers/cus_999/{suffix}").status_code == 404


def test_invoices_newest_first_and_scoped(client):
    rows = client.get("/customers/cus_001/invoices").json()
    assert [r["id"] for r in rows] == ["inv_1001", "inv_1002"]
    assert all(r["customer_id"] == "cus_001" for r in rows)


def test_incidents_filter(client):
    assert len(client.get("/incidents").json()) == 2
    open_ = client.get("/incidents", params={"status": "investigating"}).json()
    assert [i["id"] for i in open_] == ["inc_01"]


def test_refund_always_pending_human_approval(client):
    r = client.post("/customers/cus_002/refund-requests", json={"invoice_id": "inv_2001", "reason": "Not happy"})
    body = r.json()
    assert r.status_code == 202
    assert body["status"] == "pending_approval" and body["requires_human_approval"] is True
    assert body["high_value"] is False and body["amount_eur"] == 9.0
    assert len(client.get("/customers/cus_002/refund-requests").json()) == 1


def test_refund_above_50_is_flagged_high_value(client):
    body = client.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "x"}).json()
    assert body["amount_eur"] == 57.0 and body["high_value"] is True and body["status"] == "pending_approval"


def test_refund_rules(client):
    ok = {"invoice_id": "inv_1001", "reason": "x"}
    assert client.post("/customers/cus_002/refund-requests", json=ok).status_code == 404  # other customer's invoice
    assert client.post("/customers/cus_005/refund-requests", json={"invoice_id": "inv_5002", "reason": "x"}).status_code == 422
    assert client.post("/customers/cus_001/refund-requests", json=ok).status_code == 202
    assert client.post("/customers/cus_001/refund-requests", json=ok).status_code == 409


@pytest.mark.parametrize("body", [
    {"invoice_id": "inv_1001", "reason": ""},
    {"invoice_id": "inv_1001", "reason": "x" * 501},
    {"invoice_id": "../etc/passwd", "reason": "x"},
    {"reason": "x"},
])
def test_refund_input_validation(client, body):
    assert client.post("/customers/cus_001/refund-requests", json=body).status_code == 422


def test_no_route_can_approve_or_issue_a_refund(client):
    created = client.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "x"}).json()
    for method in ("put", "patch", "delete"):
        r = getattr(client, method)(f"/customers/cus_001/refund-requests/{created['id']}")
        assert r.status_code in (404, 405)
    assert client.get("/customers/cus_001/refund-requests").json()[0]["status"] == "pending_approval"


def test_refund_requests_survive_a_restart(tmp_path):
    db = str(tmp_path / "bizapi.sqlite3")
    first = TestClient(create_app(KEY, db_path=db), headers={"X-API-Key": KEY})
    created = first.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "x"}).json()
    second = TestClient(create_app(KEY, db_path=db), headers={"X-API-Key": KEY})  # a new process, same file
    assert second.get("/customers/cus_001/refund-requests").json() == [created]
    assert second.post("/customers/cus_001/refund-requests",
                       json={"invoice_id": "inv_1001", "reason": "x"}).status_code == 409


def test_db_path_from_environment(tmp_path, monkeypatch):
    db = tmp_path / "env.sqlite3"
    monkeypatch.setenv("BIZAPI_DB_PATH", str(db))
    TestClient(create_app(KEY), headers={"X-API-Key": KEY}).post(
        "/customers/cus_002/refund-requests", json={"invoice_id": "inv_2001", "reason": "x"})
    assert db.exists()


def test_stored_reason_is_data_not_sql(client):
    reason = "x'); DROP TABLE refund_requests; --"
    client.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": reason})
    assert client.get("/customers/cus_001/refund-requests").json()[0]["reason"] == reason


def test_refund_ids_are_sequential(client):
    a = client.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "x"}).json()
    b = client.post("/customers/cus_002/refund-requests", json={"invoice_id": "inv_2001", "reason": "x"}).json()
    assert (a["id"], b["id"]) == ("ref_0001", "ref_0002")
