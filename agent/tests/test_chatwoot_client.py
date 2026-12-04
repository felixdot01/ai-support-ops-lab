import asyncio
import json

import httpx2
import pytest

from hefstai_agent.chatwoot import ChatwootClient, default_headers


def test_loopback_http_marks_request_as_https():
    h = default_headers("http://127.0.0.1:3000", "tok")
    assert h == {"api_access_token": "tok", "X-Forwarded-Proto": "https"}


def test_public_or_https_urls_get_no_forwarded_header():
    assert "X-Forwarded-Proto" not in default_headers("https://support.example.com", "tok")
    assert "X-Forwarded-Proto" not in default_headers("http://chatwoot.example.com", "tok")


def client_with(handler):
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler), headers={"api_access_token": "tok"},
                              follow_redirects=False)
    return ChatwootClient("http://chatwoot.test", 1, "tok", http=http)


def recorder(responses=None):
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        status, body = (responses or {}).get((request.method, request.url.path), (200, {}))
        return httpx2.Response(status, json=body)

    return seen, handler


BASE = "/api/v1/accounts/1/conversations/7"


def test_labels_are_merged_with_existing_ones():
    seen, handler = recorder({("GET", f"{BASE}/labels"): (200, {"payload": ["vip", "urg-low"]})})
    asyncio.run(client_with(handler).add_labels(7, ["urg-high", "team-billing"]))
    assert seen == [("GET", f"{BASE}/labels", None),
                    ("POST", f"{BASE}/labels", {"labels": ["team-billing", "urg-high", "urg-low", "vip"]})]


def test_priority_and_team_calls():
    seen, handler = recorder()
    c = client_with(handler)
    asyncio.run(c.set_priority(7, "high"))
    asyncio.run(c.assign_team(7, 12))
    assert seen == [("POST", f"{BASE}/toggle_priority", {"priority": "high"}),
                    ("POST", f"{BASE}/assignments", {"team_id": 12})]


@pytest.mark.parametrize("call", [
    lambda c: c.add_labels(7, ["x"]), lambda c: c.set_priority(7, "high"), lambda c: c.assign_team(7, 1),
])
def test_http_errors_are_raised(call):
    _, handler = recorder({("GET", f"{BASE}/labels"): (401, {}), ("POST", f"{BASE}/toggle_priority"): (401, {}),
                           ("POST", f"{BASE}/assignments"): (401, {})})
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(call(client_with(handler)))


def test_redirects_are_not_followed():
    def handler(request):
        return httpx2.Response(308, headers={"location": "https://evil.test/"})

    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(client_with(handler).set_priority(7, "high"))
