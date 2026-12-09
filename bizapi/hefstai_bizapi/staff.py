"""Staff command line for refund decisions (Lab 8). Runs inside the container, so both keys stay in its environment.

    docker compose exec bizapi python -m hefstai_bizapi.staff pending
    docker compose exec bizapi python -m hefstai_bizapi.staff approve ref_0001 --by Felix --note "First payment"
    docker compose exec bizapi python -m hefstai_bizapi.staff deny ref_0002 --by Felix --note "Renewal after 7 days"

`pending` prints ids, invoices, amounts and dates only, never the customer's reason (customer text). The decision
itself is the API's: this script only sends it to http://127.0.0.1:8200 with the two keys.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BIZAPI_LOCAL_URL", "http://127.0.0.1:8200")


def call(method: str, path: str, body: dict | None = None, opener=urllib.request.urlopen):
    headers = {"X-API-Key": os.environ["BIZAPI_KEY"], "X-Staff-Key": os.environ["BIZAPI_STAFF_KEY"],
               "Content-Type": "application/json"}
    if not BASE.startswith(("http://127.0.0.1:", "http://localhost:")):
        raise SystemExit("BIZAPI_LOCAL_URL must be the API on this host (http://127.0.0.1:<port>).")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)  # noqa: S310 (checked above)
    with opener(req, timeout=5) as r:  # nosec B310
        return json.loads(r.read())


def main(argv: list[str] | None = None, opener=urllib.request.urlopen) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending", help="list refund requests waiting for a person")
    for name in ("approve", "deny"):
        d = sub.add_parser(name)
        d.add_argument("request_id")
        d.add_argument("--by", required=True, help="your name as it appears in the helpdesk")
        d.add_argument("--note", default="", help="why, in one line (staff text, not customer text)")
    a = p.parse_args(argv)
    if not os.environ.get("BIZAPI_STAFF_KEY"):
        print("BIZAPI_STAFF_KEY is not set in this container.", file=sys.stderr)
        return 2
    try:
        if a.cmd == "pending":
            rows = call("GET", "/staff/refund-requests", opener=opener)
            for r in rows:
                flag = " high value" if r["high_value"] else ""
                print(f"{r['id']}  {r['customer_id']}  {r['invoice_id']}  EUR {r['amount_eur']:.2f}  {r['created']}{flag}")
            print(f"{len(rows)} pending")
        else:
            decision = "approved" if a.cmd == "approve" else "denied"
            r = call("POST", f"/staff/refund-requests/{a.request_id}/decision",
                     {"decision": decision, "decided_by": a.by, "note": a.note}, opener=opener)
            print(f"{r['id']} {r['status']} by {r['decision']['by']} at {r['decision']['at']}")
    except urllib.error.HTTPError as e:
        print(f"refused: HTTP {e.code}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
