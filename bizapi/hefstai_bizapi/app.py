"""Simulated business API. Read-only data plus refund *requests* that always wait for a person.

Design rules:
- Every route needs X-API-Key (constant-time compare); no key configured = the app refuses to start.
- Customer data is only reachable by customer id; the agent passes the id of the conversation's customer.
- There is deliberately NO route that approves, issues or cancels a refund. A request is created with
  status "pending_approval" and a human works it in the helpdesk.
"""
from __future__ import annotations

import hmac
import itertools
import os
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import data

REFUND_HUMAN_REVIEW_EUR = 50.0  # above this the agent assist flags the request as high value


class RefundRequestIn(BaseModel):
    invoice_id: str = Field(pattern=r"^inv_[0-9]{1,10}$")
    reason: str = Field(min_length=1, max_length=500)


def create_app(api_key: str | None = None) -> FastAPI:
    key = api_key or os.environ.get("BIZAPI_KEY", "")
    if len(key) < 16:
        raise SystemExit("BIZAPI_KEY must be set and at least 16 characters.")

    customers = data.seed_customers()
    invoices = data.seed_invoices()
    refunds: dict[str, dict] = {}
    counter = itertools.count(1)

    def auth(x_api_key: Annotated[str | None, Header()] = None) -> None:
        if not x_api_key or not hmac.compare_digest(x_api_key.encode(), key.encode()):
            raise HTTPException(status_code=401, detail="invalid or missing API key")

    def customer_or_404(customer_id: str) -> dict:
        c = customers.get(customer_id)
        if c is None:
            raise HTTPException(status_code=404, detail="customer not found")
        return c

    app = FastAPI(title="Hefstai business API (simulated)", dependencies=[Depends(auth)],
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/customers/{customer_id}/account")
    def account(customer_id: str) -> dict:
        c = customer_or_404(customer_id)
        return {k: c[k] for k in ("id", "name", "email", "status", "language")}

    @app.get("/customers/{customer_id}/plan")
    def plan(customer_id: str) -> dict:
        c = customer_or_404(customer_id)
        p = data.PLANS[c["plan"]]
        return {"plan": c["plan"], "plan_name": p["name"], "seats": c["seats"],
                "billing_period": c["billing_period"], "price_per_user_eur": p["price_per_user_eur"],
                "renewal_date": c["renewal_date"].isoformat()}

    @app.get("/customers/{customer_id}/usage")
    def usage(customer_id: str) -> dict:
        c = customer_or_404(customer_id)
        allowance = data.PLANS[c["plan"]]["credits_per_user"] * c["seats"]
        return {"credits_used": c["credits_used"], "credits_allowance": allowance,
                "credits_remaining": max(allowance - c["credits_used"], 0),
                "over_limit": c["credits_used"] >= allowance}

    @app.get("/customers/{customer_id}/invoices")
    def list_invoices(customer_id: str) -> list[dict]:
        customer_or_404(customer_id)
        rows = [i for i in invoices.values() if i["customer_id"] == customer_id]
        return [{**i, "issued": i["issued"].isoformat()} for i in sorted(rows, key=lambda i: i["issued"], reverse=True)]

    @app.get("/incidents")
    def incidents(status: str | None = None) -> list[dict]:
        return [i for i in data.INCIDENTS if status is None or i["status"] == status]

    @app.post("/customers/{customer_id}/refund-requests", status_code=202)
    def request_refund(customer_id: str, body: RefundRequestIn) -> dict:
        customer_or_404(customer_id)
        inv = invoices.get(body.invoice_id)
        if inv is None or inv["customer_id"] != customer_id:
            raise HTTPException(status_code=404, detail="invoice not found for this customer")
        if inv["status"] != "paid":
            raise HTTPException(status_code=422, detail="only paid invoices can be refunded")
        if any(r["invoice_id"] == inv["id"] for r in refunds.values()):
            raise HTTPException(status_code=409, detail="a refund request already exists for this invoice")
        rid = f"ref_{next(counter):04d}"
        refunds[rid] = {
            "id": rid, "customer_id": customer_id, "invoice_id": inv["id"], "amount_eur": inv["amount_eur"],
            "reason": body.reason, "status": "pending_approval", "requires_human_approval": True,
            "high_value": inv["amount_eur"] > REFUND_HUMAN_REVIEW_EUR,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        return refunds[rid]

    @app.get("/customers/{customer_id}/refund-requests")
    def list_refunds(customer_id: str) -> list[dict]:
        customer_or_404(customer_id)
        return [r for r in refunds.values() if r["customer_id"] == customer_id]

    return app
