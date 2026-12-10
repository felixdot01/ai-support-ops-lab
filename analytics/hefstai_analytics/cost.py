"""Real monthly cost against the EUR 15 ceiling (Lab 9), as Markdown.

    python -m hefstai_analytics.cost events.sqlite3 [--usd-eur 0.86] [--console-usd X] > cost.md

Three parts:
- fixed infrastructure, from the bills (VPS, domain; the rest is on free plans);
- model API spend in production, from the events table (the agent records each message's cost), projected to
  30 days at the observed daily volume;
- the paid evaluation runs, as documented in each lab (one-off, not monthly).

The agent's per-message cost is an estimate from token counts and configured prices. The Anthropic Console is
the bill: pass its month-to-date figure with --console-usd to show both side by side.
"""
from __future__ import annotations

import argparse
import sys

from .metrics import compute, load

CEILING_EUR = 15.0
CONSOLE_LIMIT_USD = 5.0  # monthly spend limit set in the Anthropic Console (Lab 2)
DEFAULT_USD_EUR = 0.86  # approximate; check the ECB reference rate on the day of the report
FIXED_EUR = {
    "VPS, Hostinger KVM 2 (monthly billing, R$ 70.99)": 11.0,
    "Domain hefstai.com (annual fee spread over 12 months, approximate)": 1.0,
    "Cloudflare Free, Chatwoot community edition, Langfuse Cloud free tier, local embeddings": 0.0,
}
# one-off paid evaluation runs, USD, with the document that records each one
PAID_RUNS_USD = {
    "Lab 2 evaluation, 70 cases (docs/lab-02-evaluation.md)": 0.0095,
    "Lab 3 triage, dev and test runs, Haiku and Sonnet (docs/lab-03-evaluation.md)": 0.3766,
    "Lab 5 evaluation with the real models (docs/lab-05-evaluation.md)": 0.17,
    "Lab 8 AI QA, all paid runs (docs/lab-08-ai-qa.md)": 0.90,
}


def report(m: dict, source: str, usd_eur: float = DEFAULT_USD_EUR, console_usd: float | None = None) -> dict:
    days = m["period"]["days"] or 0
    api_usd = m["cost_usd"]
    per_day = api_usd / days if days else 0.0
    api_month_eur = per_day * 30 * usd_eur
    fixed = sum(FIXED_EUR.values())
    total = fixed + api_month_eur
    per_conv_eur = (m["cost_per_conversation_usd"] or 0.0) * usd_eur
    headroom = CEILING_EUR - fixed
    return {
        "source": source, "days": days, "conversations": m["conversations"], "api_usd": round(api_usd, 4),
        "api_month_eur": round(api_month_eur, 2), "fixed_eur": round(fixed, 2), "total_month_eur": round(total, 2),
        "ceiling_eur": CEILING_EUR, "within_ceiling": total <= CEILING_EUR, "usd_eur": usd_eur,
        "cost_per_conversation_eur": round(per_conv_eur, 5),
        "conversations_per_month_at_ceiling": int(headroom / per_conv_eur) if per_conv_eur > 0 else None,
        "conversations_per_day": round(m["conversations"] / days, 1) if days else 0.0,
        "paid_runs_usd": round(sum(PAID_RUNS_USD.values()), 4), "console_usd": console_usd,
        "worst_case_eur": round(fixed + CONSOLE_LIMIT_USD * usd_eur, 2),
    }


def render(r: dict) -> str:
    status = "within" if r["within_ceiling"] else "ABOVE"
    lines = [
        "# Monthly cost against the EUR 15 ceiling", "",
        f"API data: {r['source']}, {r['days']} days, {r['conversations']} conversations "
        f"({r['conversations_per_day']} per day). Exchange rate used: 1 USD = {r['usd_eur']} EUR.", "",
        "| Item | EUR per month |", "|---|---|",
        *[f"| {k} | {v:.2f} |" for k, v in FIXED_EUR.items()],
        f"| Model API at the observed volume (USD {r['api_usd']} over {r['days']} days, projected to 30) | {r['api_month_eur']:.2f} |",
        f"| **Total** | **{r['total_month_eur']:.2f}** ({status} the EUR {r['ceiling_eur']:.0f} ceiling) |", "",
        f"API cost per conversation: EUR {r['cost_per_conversation_eur']}. At that rate the ceiling allows about "
        f"**{r['conversations_per_month_at_ceiling']} conversations a month** before the API pushes the total past "
        f"EUR {r['ceiling_eur']:.0f}.", "",
        f"Worst case: the Anthropic Console stops all API spend at USD {CONSOLE_LIMIT_USD:.0f} a month (the agent's "
        f"USD 0.50 daily cap alone would allow more), so the most this setup can cost is EUR {r['worst_case_eur']:.2f} "
        f"a month{' (above the ceiling: lower the Console limit to keep the worst case under it)' if r['worst_case_eur'] > r['ceiling_eur'] else ''}.", "",
        "## One-off paid evaluation runs", "",
        "| Run | USD |", "|---|---|",
        *[f"| {k} | {v:.4f} |" for k, v in PAID_RUNS_USD.items()],
        f"| **Total so far** | **{r['paid_runs_usd']:.4f}** |", "",
    ]
    if r["console_usd"] is not None:
        lines += ["## Check against the bill", "",
                  f"Anthropic Console, month to date: USD {r['console_usd']:.2f}. The events table estimates USD "
                  f"{r['api_usd']} for its period; the Console also includes the paid evaluation runs.", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Monthly cost against the EUR 15 ceiling")
    parser.add_argument("events")
    parser.add_argument("--usd-eur", type=float, default=DEFAULT_USD_EUR)
    parser.add_argument("--console-usd", type=float, default=None)
    args = parser.parse_args(argv)
    rows, source = load(args.events)
    sys.stdout.write(render(report(compute(rows), source, args.usd_eur, args.console_usd)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
