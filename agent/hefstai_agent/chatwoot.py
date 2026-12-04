"""Minimal Chatwoot API client using the agent bot's own access token (not an admin token)."""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx2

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
    def __init__(self, base_url: str, account_id: int, bot_token: str, http: httpx2.AsyncClient | None = None):
        self.base = f"{base_url}/api/v1/accounts/{account_id}/conversations"
        self.http = http or httpx2.AsyncClient(
            timeout=15.0, headers=default_headers(base_url, bot_token), follow_redirects=False
        )

    async def send_message(self, conversation_id: int, content: str, private: bool = False) -> None:
        r = await self.http.post(
            f"{self.base}/{conversation_id}/messages",
            json={"content": content, "message_type": "outgoing", "private": private},
        )
        r.raise_for_status()

    async def hand_off(self, conversation_id: int) -> None:
        """Move the conversation from the bot (pending) to the human queue (open)."""
        r = await self.http.post(f"{self.base}/{conversation_id}/toggle_status", json={"status": "open"})
        r.raise_for_status()

    async def get_labels(self, conversation_id: int) -> list[str]:
        r = await self.http.get(f"{self.base}/{conversation_id}/labels")
        r.raise_for_status()
        return list(r.json().get("payload") or [])

    async def add_labels(self, conversation_id: int, labels: list[str]) -> None:
        """Chatwoot replaces the whole label list on POST, so read the current labels and merge first."""
        merged = sorted(set(await self.get_labels(conversation_id)) | set(labels))
        r = await self.http.post(f"{self.base}/{conversation_id}/labels", json={"labels": merged})
        r.raise_for_status()

    async def set_priority(self, conversation_id: int, priority: str) -> None:
        r = await self.http.post(f"{self.base}/{conversation_id}/toggle_priority", json={"priority": priority})
        r.raise_for_status()

    async def assign_team(self, conversation_id: int, team_id: int) -> None:
        r = await self.http.post(f"{self.base}/{conversation_id}/assignments", json={"team_id": team_id})
        r.raise_for_status()

    async def aclose(self) -> None:
        await self.http.aclose()
