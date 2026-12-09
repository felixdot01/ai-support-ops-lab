"""Retries with backoff and jitter (Lab 7): the policy, the Chatwoot and business API clients."""
import asyncio
import json

import httpx2
import pytest

from hefstai_agent.bizapi import BizApiClient
from hefstai_agent.chatwoot import ChatwootClient
from hefstai_agent.retry import NO_RETRY, RetryPolicy, not_delivered, retry_after_seconds, transient, with_retries

REQ = httpx2.Request("POST", "http://x.test/")


def status_error(code, headers=None):
    return httpx2.HTTPStatusError("err", request=REQ, response=httpx2.Response(code, headers=headers or {}, request=REQ))


@pytest.mark.parametrize("error, idempotent_retry, non_idempotent_retry", [
    (httpx2.ConnectError("refused"), True, True),
    (httpx2.ConnectTimeout("slow connect"), True, True),
    (httpx2.ReadTimeout("slow answer"), True, False),        # the request may have been stored
    (status_error(429), True, True),                         # refused before any work
    (status_error(502), True, False),
    (status_error(503), True, False),
    (status_error(504), True, False),
    (status_error(500), False, False),                       # a bug, not a blip
    (status_error(401), False, False),                       # a wrong token does not fix itself
    (status_error(404), False, False),
    (ValueError("bad"), False, False),
])
def test_what_is_retried(error, idempotent_retry, non_idempotent_retry):
    assert transient(error) is idempotent_retry
    assert not_delivered(error) is non_idempotent_retry


def test_full_jitter_backoff_doubles_up_to_the_cap():
    p = RetryPolicy(attempts=6, base_seconds=0.5, max_seconds=4.0)
    caps = [p.delay(n, ValueError(), rand=lambda: 1.0) for n in range(6)]
    assert caps == [0.5, 1.0, 2.0, 4.0, 4.0, 4.0]
    assert p.delay(3, ValueError(), rand=lambda: 0.25) == 1.0  # a random point below the cap


@pytest.mark.parametrize("header, expected", [("2", 2.0), ("0", 0.0), ("120", 4.0), ("soon", None), ("-1", None)])
def test_retry_after_is_honoured_and_capped(header, expected):
    e = status_error(429, {"retry-after": header})
    if expected is None:
        assert retry_after_seconds(e) is None
    else:
        assert RetryPolicy(max_seconds=4.0).delay(0, e, rand=lambda: 0.0) == expected


def run_with(outcomes, policy, should_retry=transient):
    calls, waits = [], []

    async def call():
        calls.append(1)
        outcome = outcomes[len(calls) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def sleep(s):
        waits.append(s)

    result = asyncio.run(with_retries(call, policy, should_retry, sleep=sleep, rand=lambda: 1.0))
    return result, len(calls), waits


def test_succeeds_after_transient_errors():
    result, calls, waits = run_with([status_error(503), httpx2.ConnectError("x"), "ok"], RetryPolicy(attempts=3))
    assert (result, calls, waits) == ("ok", 3, [0.5, 1.0])


def test_gives_up_after_the_last_attempt_and_raises_the_last_error():
    last = status_error(504)
    with pytest.raises(httpx2.HTTPStatusError) as info:
        run_with([status_error(503), status_error(502), last], RetryPolicy(attempts=3))
    assert info.value is last


def test_non_retryable_error_is_raised_at_once():
    with pytest.raises(httpx2.HTTPStatusError):
        run_with([status_error(401), "never"], RetryPolicy(attempts=3))


def test_no_retry_policy_calls_once():
    with pytest.raises(httpx2.HTTPStatusError):
        run_with([status_error(503), "never"], NO_RETRY)


# --- clients ---------------------------------------------------------------------------------------------------

FAST = RetryPolicy(attempts=3, base_seconds=0.0, max_seconds=0.0)  # no real waiting in tests


def scripted(statuses):
    """A transport that answers with the given statuses in order (an exception instance is raised instead)."""
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        s = statuses[min(len(seen), len(statuses)) - 1]
        if isinstance(s, Exception):
            raise s
        return httpx2.Response(s, json={"payload": []})

    return seen, httpx2.AsyncClient(transport=httpx2.MockTransport(handler), follow_redirects=False)


def chatwoot(statuses, policy=FAST):
    seen, http = scripted(statuses)
    return seen, ChatwootClient("http://chatwoot.test", 1, "tok", http=http, retry=policy)


def test_hand_off_is_retried_on_503_and_the_retry_is_logged_without_content(caplog):
    seen, c = chatwoot([503, 200])
    with caplog.at_level("WARNING", logger="hefstai_agent"):
        asyncio.run(c.hand_off(7))
    assert len(seen) == 2
    assert json.loads(caplog.records[0].getMessage()) == {"http_retry": "chatwoot", "call": "toggle_status", "error": 503}


def test_reply_is_not_repeated_after_a_502_so_the_customer_never_sees_it_twice():
    seen, c = chatwoot([502, 200])
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(c.send_message(7, "hello"))
    assert len(seen) == 1


@pytest.mark.parametrize("first", [429, httpx2.ConnectError("refused")])
def test_reply_is_retried_when_it_certainly_did_not_arrive(first):
    seen, c = chatwoot([first, 200])
    asyncio.run(c.send_message(7, "hello"))
    assert len(seen) == 2


def test_401_is_not_retried():
    seen, c = chatwoot([401, 200])
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(c.set_priority(7, "high"))
    assert len(seen) == 1


def test_labels_retry_the_failed_step_only():
    seen, c = chatwoot([200, 503, 200])  # GET ok, POST 503, POST ok
    asyncio.run(c.add_labels(7, ["x"]))
    assert seen == [("GET", "/api/v1/accounts/1/conversations/7/labels"),
                    ("POST", "/api/v1/accounts/1/conversations/7/labels"),
                    ("POST", "/api/v1/accounts/1/conversations/7/labels")]


def test_business_api_reads_are_retried_but_a_refund_request_is_not():
    seen, http = scripted([httpx2.ConnectError("down"), 200])
    asyncio.run(BizApiClient("http://bizapi.test", "k", http=http, retry=FAST).usage("cus_001"))
    assert len(seen) == 2

    seen, http = scripted([503, 202])
    with pytest.raises(httpx2.HTTPStatusError):
        asyncio.run(BizApiClient("http://bizapi.test", "k", http=http, retry=FAST)
                    .create_refund_request("cus_001", "inv_1001", "x"))
    assert len(seen) == 1
