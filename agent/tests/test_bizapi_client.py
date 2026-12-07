import asyncio
import json

import httpx2
import pytest

from hefstai_agent.bizapi import BizApiClient


def client_with(handler):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), headers={"X-API-Key": "k"}, follow_redirects=False)
    return BizApiClient("http://bizapi.test/", "k", http=http)


def recorder(status=200, body=None):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, dict(request.url.params),
                     json.loads(request.content) if request.content else None))
        return httpx2.Response(status, json=body if body is not None else {})

    return seen, handler


def test_read_calls_use_the_expected_paths():
    seen, handler = recorder()
    c = client_with(handler)
    for call in (c.account("cus_001"), c.plan("cus_001"), c.usage("cus_001"), c.invoices("cus_001"),
                 c.incidents(), c.incidents("investigating")):
        asyncio.run(call)
    assert [(m, p, q) for m, p, q, _ in seen] == [
        ("GET", "/customers/cus_001/account", {}), ("GET", "/customers/cus_001/plan", {}),
        ("GET", "/customers/cus_001/usage", {}), ("GET", "/customers/cus_001/invoices", {}),
        ("GET", "/incidents", {}), ("GET", "/incidents", {"status": "investigating"}),
    ]


def test_refund_request_is_a_post_with_a_trimmed_reason():
    seen, handler = recorder(202, {"status": "pending_approval"})
    out = asyncio.run(client_with(handler).create_refund_request("cus_001", "inv_1001", "x" * 900))
    assert out["status"] == "pending_approval"
    method, path, _, body = seen[0]
    assert (method, path) == ("POST", "/customers/cus_001/refund-requests")
    assert body["invoice_id"] == "inv_1001" and len(body["reason"]) == 500


@pytest.mark.parametrize("bad", ["", "cus_", "../admin", "cus_001/../x", "cus_1;drop", "CUS_001", "cus_" + "9" * 11])
def test_bad_customer_ids_never_reach_the_network(bad):
    seen, handler = recorder()
    with pytest.raises(ValueError):
        asyncio.run(client_with(handler).account(bad))
    with pytest.raises(ValueError):
        asyncio.run(client_with(handler).create_refund_request(bad, "inv_1", "x"))
    assert seen == []


def test_bad_invoice_id_is_refused():
    seen, handler = recorder()
    with pytest.raises(ValueError):
        asyncio.run(client_with(handler).create_refund_request("cus_001", "inv_1/../x", "x"))
    assert seen == []


def test_http_errors_are_raised_and_redirects_not_followed():
    _, handler = recorder(404)
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(client_with(handler).plan("cus_999"))

    def redirect(request):
        return httpx2.Response(308, headers={"location": "https://evil.test/"})

    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(client_with(redirect).plan("cus_001"))
