"""Retries with exponential backoff and full jitter for the agent's own HTTP calls (Chatwoot, business API).

The Anthropic SDK already retries with exponential backoff and jitter (`max_retries` on each client), so model
calls do not go through here.

Two kinds of failure are retried:
- `transient`: the call may not have worked and repeating it is harmless (connection or timeout errors, 429, 502,
  503, 504). Used for idempotent calls: reading, setting a status, labels, priority, team.
- `not_delivered`: the request certainly did not reach the server, or was refused before any work (connect
  errors, 429). Used for calls that must not run twice, such as posting a message: a timeout after the request
  was sent could mean Chatwoot already stored the message, and a retry would show it twice.
"""
from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

import httpx2

T = TypeVar("T")

RETRY_STATUS = {429, 502, 503, 504}


def _status(e: BaseException) -> int | None:
    return e.response.status_code if isinstance(e, httpx2.HTTPStatusError) else None


def transient(e: BaseException) -> bool:
    return isinstance(e, httpx2.TransportError) or _status(e) in RETRY_STATUS


def not_delivered(e: BaseException) -> bool:
    return isinstance(e, (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout)) or _status(e) == 429


def retry_after_seconds(e: BaseException) -> float | None:
    """Seconds from a Retry-After header in seconds; dates and junk are ignored."""
    if not isinstance(e, httpx2.HTTPStatusError):
        return None
    value = e.response.headers.get("retry-after", "")
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3            # total tries, the first one included; 1 = no retry
    base_seconds: float = 0.5    # the cap of the first wait; doubles each time
    max_seconds: float = 4.0     # no single wait is longer, Retry-After included

    def delay(self, retry: int, e: BaseException, rand: Callable[[], float] = random.random) -> float:
        """Full jitter: a random wait between 0 and min(max, base * 2**retry). A server's Retry-After wins, capped."""
        hinted = retry_after_seconds(e)
        if hinted is not None:
            return min(hinted, self.max_seconds)
        return rand() * min(self.max_seconds, self.base_seconds * 2 ** retry)


NO_RETRY = RetryPolicy(attempts=1)


async def with_retries(call: Callable[[], Awaitable[T]], policy: RetryPolicy, should_retry: Callable[[BaseException], bool],
                       on_retry: Callable[[BaseException], None] | None = None,
                       sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                       rand: Callable[[], float] = random.random) -> T:
    """Run `call` (a function that makes a new request each time) until it works, the error is not retryable or
    the attempts run out. The last error is raised unchanged."""
    for retry in range(policy.attempts):
        try:
            return await call()
        except Exception as e:
            if retry == policy.attempts - 1 or not should_retry(e):
                raise
            if on_retry is not None:
                on_retry(e)
            await sleep(policy.delay(retry, e, rand))
    raise AssertionError("unreachable")  # pragma: no cover
