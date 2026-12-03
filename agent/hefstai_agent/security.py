"""Webhook authentication: Chatwoot HMAC signature, timestamp window and duplicate deliveries.

Chatwoot signs agent-bot webhooks as
    X-Chatwoot-Timestamp: <unix seconds>
    X-Chatwoot-Signature: sha256=HMAC_SHA256(secret, "<timestamp>.<raw body>")
"""
from __future__ import annotations

import hashlib
import hmac
import time
from collections import OrderedDict


def verify_signature(
    secret: str,
    raw_body: bytes,
    timestamp: str | None,
    signature: str | None,
    tolerance_seconds: int = 300,
    now: float | None = None,
) -> bool:
    if not secret or not timestamp or not signature or not signature.startswith("sha256="):
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance_seconds:
        return False  # stale or from the future: possible replay
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))


class SeenKeys:
    """Remembers recent keys (bounded, time-limited) to drop duplicate deliveries and retries."""

    def __init__(self, ttl_seconds: int = 3600, max_items: int = 10000):
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._items: OrderedDict[str, float] = OrderedDict()

    def seen_before(self, key: str, now: float | None = None) -> bool:
        current = time.time() if now is None else now
        while self._items and (
            len(self._items) > self.max_items or next(iter(self._items.values())) < current - self.ttl
        ):
            self._items.popitem(last=False)
        if key in self._items:
            return True
        self._items[key] = current
        return False
