"""Minimal Chatwoot API client using the agent bot's own access token (not an admin token)."""
from __future__ import annotations

import httpx2


class ChatwootClient:
    def __init__(self, base_url: str, account_id: int, bot_token: str, http: httpx2.AsyncClient | None = None):
        self.base = f"{base_url}/api/v1/accounts/{account_id}/conversations"
        self.http = http or httpx2.AsyncClient(timeout=15.0, headers={"api_access_token": bot_token})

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

    async def aclose(self) -> None:
        await self.http.aclose()
