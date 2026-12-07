"""Synthetic business data. Fictional customers; nothing here comes from real people."""
from __future__ import annotations

from datetime import date

PLANS = {
    "free": {"name": "Free", "price_per_user_eur": 0, "credits_per_user": 50},
    "starter": {"name": "Starter", "price_per_user_eur": 9, "credits_per_user": 1000},
    "pro": {"name": "Pro", "price_per_user_eur": 19, "credits_per_user": 5000},
    "business": {"name": "Business", "price_per_user_eur": 39, "credits_per_user": 15000},
}


def _customer(cid, name, email, plan, seats, billing, language, used, renewal):
    return {
        "id": cid, "name": name, "email": email, "plan": plan, "seats": seats,
        "billing_period": billing, "language": language, "status": "active",
        "credits_used": used, "renewal_date": renewal,
    }


def seed_customers() -> dict[str, dict]:
    rows = [
        _customer("cus_001", "Ana Souza", "ana@example.test", "pro", 3, "monthly", "pt", 4200, date(2026, 12, 20)),
        _customer("cus_002", "Liam Carter", "liam@example.test", "starter", 1, "monthly", "en", 980, date(2026, 12, 28)),
        _customer("cus_003", "Marta Lima", "marta@example.test", "business", 8, "annual", "pt", 61000, date(2027, 3, 1)),
        _customer("cus_004", "Noah Bauer", "noah@example.test", "free", 1, "monthly", "en", 50, date(2026, 12, 31)),
        _customer("cus_005", "Sofia Rossi", "sofia@example.test", "pro", 10, "annual", "en", 20100, date(2027, 1, 15)),
    ]
    return {r["id"]: r for r in rows}


def seed_invoices() -> dict[str, dict]:
    def inv(iid, cid, amount, issued, status="paid", description=""):
        return {"id": iid, "customer_id": cid, "amount_eur": amount, "issued": issued,
                "status": status, "description": description}
    rows = [
        inv("inv_1001", "cus_001", 57.0, date(2026, 12, 1), description="Pro, 3 seats, monthly"),
        inv("inv_1002", "cus_001", 57.0, date(2026, 11, 1), description="Pro, 3 seats, monthly"),
        inv("inv_2001", "cus_002", 9.0, date(2026, 12, 5), description="Starter, 1 seat, monthly"),
        inv("inv_3001", "cus_003", 3744.0, date(2026, 3, 1), description="Business, 8 seats, annual"),
        inv("inv_5001", "cus_005", 1900.0, date(2026, 1, 15), description="Pro, 10 seats, annual"),
        inv("inv_5002", "cus_005", 19.0, date(2026, 12, 2), status="failed", description="Top-up pack"),
    ]
    return {r["id"]: r for r in rows}


INCIDENTS = [
    {"id": "inc_01", "title": "Slow document generation", "status": "investigating",
     "started": "2026-12-07T08:10:00Z", "components": ["generation"]},
    {"id": "inc_00", "title": "File upload errors", "status": "resolved",
     "started": "2026-12-03T14:00:00Z", "components": ["uploads"]},
]
