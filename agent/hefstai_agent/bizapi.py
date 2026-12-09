"""Client for the simulated business API (bizapi/). Read-only data plus refund *requests*.

The API never approves a refund: create_refund_request only opens a request that waits for a person.
The API trusts the customer id given here; the caller must take it from a verified source.
"""
from __future__ import annotations

import json
import logging
import re

import httpx2

from .retry import NO_RETRY, RetryPolicy, transient, with_retries

log = logging.getLogger("hefstai_agent")

CUSTOMER_ID = re.compile(r"^cus_[0-9]{1,10}$")
INVOICE_ID = re.compile(r"^inv_[0-9]{1,10}$")


class BizApiClient:
    def __init__(self, base_url: str, api_key: str, http: httpx2.AsyncClient | None = None,
                 retry: RetryPolicy = NO_RETRY):
        self.base = base_url.rstrip("/")
        self.retry = retry  # reads only; a refund request is never repeated (the caller hands off instead)
        # redirects are never followed, so the key cannot be sent to another host
        self.http = http or httpx2.AsyncClient(timeout=5.0, headers={"X-API-Key": api_key}, follow_redirects=False)

    @staticmethod
    def _customer(customer_id: str) -> str:
        if not CUSTOMER_ID.fullmatch(customer_id):  # keeps odd characters out of the URL path
            raise ValueError("invalid customer id")
        return customer_id

    async def _get(self, path: str, **params: str):
        async def once():
            r = await self.http.get(f"{self.base}{path}", params=params or None)
            r.raise_for_status()
            return r.json()

        def note(e: BaseException) -> None:
            status = e.response.status_code if isinstance(e, httpx2.HTTPStatusError) else type(e).__name__
            log.warning(json.dumps({"http_retry": "bizapi", "call": path.rsplit("/", 1)[-1], "error": status}))

        return await with_retries(once, self.retry, transient, note)

    async def account(self, customer_id: str) -> dict:
        return await self._get(f"/customers/{self._customer(customer_id)}/account")

    async def plan(self, customer_id: str) -> dict:
        return await self._get(f"/customers/{self._customer(customer_id)}/plan")

    async def usage(self, customer_id: str) -> dict:
        return await self._get(f"/customers/{self._customer(customer_id)}/usage")

    async def invoices(self, customer_id: str) -> list[dict]:
        return await self._get(f"/customers/{self._customer(customer_id)}/invoices")

    async def incidents(self, status: str | None = None) -> list[dict]:
        return await self._get("/incidents", **({"status": status} if status else {}))

    async def refund_requests(self, customer_id: str) -> list[dict]:
        """The customer's refund requests with their status: pending_approval, or a person's approved / denied."""
        return await self._get(f"/customers/{self._customer(customer_id)}/refund-requests")

    async def create_refund_request(self, customer_id: str, invoice_id: str, reason: str) -> dict:
        """Open a refund request. The answer always has status "pending_approval"."""
        if not INVOICE_ID.fullmatch(invoice_id):
            raise ValueError("invalid invoice id")
        r = await self.http.post(
            f"{self.base}/customers/{self._customer(customer_id)}/refund-requests",
            json={"invoice_id": invoice_id, "reason": reason[:500]},
        )
        r.raise_for_status()
        return r.json()

    async def aclose(self) -> None:
        await self.http.aclose()
