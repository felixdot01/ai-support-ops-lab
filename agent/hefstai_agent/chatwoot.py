"""Minimal Chatwoot API client using the agent bot's own access token (not an admin token).

Every call is retried on transient errors with backoff (retry.py). Posting a message is retried only when the
request certainly did not arrive, so a customer never sees the same reply twice.
"""
from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

import httpx2

from .retry import NO_RETRY, RetryPolicy, not_delivered, transient, with_retries

log = logging.getLogger("hefstai_agent")

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def default_headers(base_url: str, bot_token: str) -> dict[str, str]:
    """Headers for every call. Redirects are never followed, so the token cannot leak to another host.

    Chatwoot with FORCE_SSL redirects plain-http calls to https (308). On the loopback interface the
    traffic never leaves the server, so the agent says the request is already secure, the same header
    Caddy sends for public traffic.
    """
    headers = {"api_access_token": bot_token}
    parts = urlsplit(base_url)
    if parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS:
        headers["X-Forwarded-Proto"] = "https"
    return headers


class ChatwootClient:
    def __init__(self, base_url: str, account_id: int, bot_token: str, http: httpx2.AsyncClient | None = None,
                 retry: RetryPolicy = NO_RETRY):
        self.base = f"{base_url}/api/v1/accounts/{account_id}/conversations"
        self.http = http or httpx2.AsyncClient(
            timeout=15.0, headers=default_headers(base_url, bot_token), follow_redirects=False
        )
        self.retry = retry

    async def _call(self, method: str, url: str, payload: dict | None = None, idempotent: bool = True):
        async def once():
            r = await self.http.request(method, url, json=payload)
            r.raise_for_status()
            return r

        def note(e: BaseException) -> None:  # the path's last part and the error, never the payload
            status = e.response.status_code if isinstance(e, httpx2.HTTPStatusError) else type(e).__name__
            log.warning(json.dumps({"http_retry": "chatwoot", "call": url.rsplit("/", 1)[-1], "error": status}))

        return await with_retries(once, self.retry, transient if idempotent else not_delivered, note)

    async def send_message(self, conversation_id: int, content: str, private: bool = False) -> None:
        await self._call("POST", f"{self.base}/{conversation_id}/messages",
                         {"content": content, "message_type": "outgoing", "private": private}, idempotent=False)

    async def hand_off(self, conversation_id: int) -> None:
        """Move the conversation from the bot (pending) to the human queue (open)."""
        await self._call("POST", f"{self.base}/{conversation_id}/toggle_status", {"status": "open"})

    async def get_labels(self, conversation_id: int) -> list[str]:
        r = await self._call("GET", f"{self.base}/{conversation_id}/labels")
        return list(r.json().get("payload") or [])

    async def add_labels(self, conversation_id: int, labels: list[str]) -> None:
        """Chatwoot replaces the whole label list on POST, so read the current labels and merge first."""
        merged = sorted(set(await self.get_labels(conversation_id)) | set(labels))
        await self._call("POST", f"{self.base}/{conversation_id}/labels", {"labels": merged})

    async def set_priority(self, conversation_id: int, priority: str) -> None:
        await self._call("POST", f"{self.base}/{conversation_id}/toggle_priority", {"priority": priority})

    async def assign_team(self, conversation_id: int, team_id: int) -> None:
        await self._call("POST", f"{self.base}/{conversation_id}/assignments", {"team_id": team_id})

    async def open_conversations(self, page: int) -> list[dict]:
        """One page (25) of the conversations waiting for people (status open), as Chatwoot returns them."""
        r = await self._call("GET", f"{self.base}?status=open&assignee_type=all&page={int(page)}")
        data = r.json().get("data") or {}
        return list(data.get("payload") or [])

    async def aclose(self) -> None:
        await self.http.aclose()
