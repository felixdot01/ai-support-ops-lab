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
    "Cloudflare Free, Chatwoot community edition, local embeddings": 0.0,
}
# one-off paid evaluation runs, USD, with the document that records each one
PAID_RUNS_USD = {
    "Lab 2 evaluation, 70 cases (docs/lab-02-evaluation.md)": 0.0095,
    "Lab 3 triage, dev and test runs, Haiku and Sonnet (docs/lab-03-evaluation.md)": 0.3766,
    "Lab 5 evaluation with the real models (docs/lab-05-evaluation.md)": 0.17,
    "Lab 8 AI QA, all paid runs (docs/lab-08-ai-qa.md)": 0.90,
}


# If it ran live: measured unit costs (USD) and current plan prices, used for the production scenarios
TRIAGE_USD_PER_MESSAGE = 0.00016   # Haiku 5.5 triage, Lab 3 test run (USD 0.0158 per 100 tickets)
CHECK_SHARE_OF_ANSWER = 0.89       # Sonnet 5.5 fact check: share of an answered message's cost (Lab 5, v2 plan)
LANGFUSE_UNITS_PER_MESSAGE = 11    # one trace, one root span and up to 9 graph-node observations
LANGFUSE_FREE_UNITS = 50_000       # Hobby plan, free, 30-day retention (langfuse.com/pricing, December 2026)
LANGFUSE_CORE_USD, LANGFUSE_CORE_UNITS, LANGFUSE_EXTRA_USD_PER_100K = 29.0, 100_000, 8.0
DAILY_CAP_USD = 0.50               # DAILY_BUDGET_USD in the agent: above it every message is handed off
SCENARIOS = (10, 100, 1000)        # conversations per day


def langfuse_usd(units: float) -> float:
    if units <= LANGFUSE_FREE_UNITS:
        return 0.0
    extra = max(0.0, units - LANGFUSE_CORE_UNITS)
    return LANGFUSE_CORE_USD + LANGFUSE_EXTRA_USD_PER_100K * extra / 100_000


def production(m: dict, usd_eur: float = DEFAULT_USD_EUR) -> list[dict]:
    """Monthly cost per item if the operation ran live at 10, 100 and 1,000 conversations a day, using the
    observed mix (messages per conversation, share answered) and the measured unit costs."""
    n = m["conversations"] or 1
    messages_per_conv = m["messages"] / n
    triage = TRIAGE_USD_PER_MESSAGE * m["messages"]
    rest = max(0.0, m["cost_usd"] - triage)  # answers, checks and hand-off drafts
    check, answer = rest * CHECK_SHARE_OF_ANSWER, rest * (1 - CHECK_SHARE_OF_ANSWER)
    out = []
    for per_day in SCENARIOS:
        conv_month = per_day * 30
        scale = conv_month / n
        api = {"Triage, Haiku 5.5": triage * scale, "Answer, Haiku 5.5": answer * scale,
               "Fact check, Sonnet 5.5": check * scale}
        units = conv_month * messages_per_conv * LANGFUSE_UNITS_PER_MESSAGE
        items = {**{k: v * usd_eur for k, v in api.items()},
                 "Langfuse Cloud traces": langfuse_usd(units) * usd_eur, **{k: v for k, v in FIXED_EUR.items()}}
        api_per_day = sum(api.values()) / 30
        out.append({"per_day": per_day, "items": {k: round(v, 2) for k, v in items.items()},
                    "total_eur": round(sum(items.values()), 2), "langfuse_units": int(units),
                    "api_usd_per_day": round(api_per_day, 2), "daily_cap_hit": api_per_day > DAILY_CAP_USD,
                    "console_limit_hit": sum(api.values()) > CONSOLE_LIMIT_USD})
    return out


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
        "production": production(m, usd_eur),
    }


def render(r: dict) -> str:
    status = "within" if r["within_ceiling"] else "ABOVE"
    lines = [
        "# Monthly cost against the EUR 15 ceiling", "",
        f"API data: {r['source']}, {r['days']} days, {r['conversations']} conversations "
        f"({r['conversations_per_day']} per day). Exchange rate used: 1 USD = {r['usd_eur']} EUR.", "",
        "| Item | EUR per month |", "|---|---|",
        *[f"| {k} | {v:.2f} |" for k, v in FIXED_EUR.items()],
        "| Langfuse Cloud traces (Hobby plan, free at this volume) | 0.00 |",
        f"| Model API at the observed volume (USD {r['api_usd']} over {r['days']} days, projected to 30) | {r['api_month_eur']:.2f} |",
        f"| **Total** | **{r['total_month_eur']:.2f}** ({status} the EUR {r['ceiling_eur']:.0f} ceiling) |", "",
        f"API cost per conversation: EUR {r['cost_per_conversation_eur']}. At that rate the ceiling allows about "
        f"**{r['conversations_per_month_at_ceiling']} conversations a month** before the API pushes the total past "
        f"EUR {r['ceiling_eur']:.0f}.", "",
        f"Worst case: the Anthropic Console stops all API spend at USD {CONSOLE_LIMIT_USD:.0f} a month (the agent's "
        f"USD 0.50 daily cap alone would allow more), so the most this setup can cost is EUR {r['worst_case_eur']:.2f} "
        f"a month{' (above the ceiling: lower the Console limit to keep the worst case under it)' if r['worst_case_eur'] > r['ceiling_eur'] else ''}.", "",
        "## If it ran live: cost per item", "",
        "Monthly cost at three volumes, with this data's mix of messages per conversation and answers, the measured "
        "unit costs (triage USD 0.00016 a message; the Sonnet check about 89% of an answer) and Langfuse's current "
        "plans (Hobby free up to 50k units; Core USD 29 with 100k, then USD 8 per 100k). EUR per month.", "",
        "| Item | " + " | ".join(f"{s['per_day']} conv./day" for s in r["production"]) + " |",
        "|---|" + "---|" * len(r["production"]),
        *[f"| {item} | " + " | ".join(f"{s['items'][item]:.2f}" for s in r["production"]) + " |"
          for item in r["production"][0]["items"]],
        "| **Total** | " + " | ".join(f"**{s['total_eur']:.2f}**" for s in r["production"]) + " |",
        "| Within EUR 15? | " + " | ".join("yes" if s["total_eur"] <= r["ceiling_eur"] else "no"
                                         for s in r["production"]) + " |",
        "| Langfuse units a month | " + " | ".join(f"{s['langfuse_units']:,}" for s in r["production"]) + " |",
        "| API spend a day (USD) | " + " | ".join(f"{s['api_usd_per_day']:.2f}" for s in r["production"]) + " |", "",
        "What would have to change to run live at those volumes:", "",
        *[f"- At {s['per_day']} conversations a day: "
          + "; ".join(x for x in (
              f"raise `DAILY_BUDGET_USD` above USD {s['api_usd_per_day']:.2f} (today USD {DAILY_CAP_USD:.2f}, above it every message goes to a person)"
              if s["daily_cap_hit"] else "",
              f"raise the Anthropic Console limit (today USD {CONSOLE_LIMIT_USD:.0f} a month)" if s["console_limit_hit"] else "",
              "Langfuse Core plan" if s["langfuse_units"] > LANGFUSE_FREE_UNITS else "",
          ) if x) + ("." if (s["daily_cap_hit"] or s["console_limit_hit"] or s["langfuse_units"] > LANGFUSE_FREE_UNITS)
                     else "nothing, the current limits and free plans hold.")
          for s in r["production"]],
        "- Not priced here: the people who answer handed-off conversations (the largest real cost of a support "
        "operation), an offsite backup service (today a copy on the maintainer's computer) and a bigger VPS. The "
        "KVM 2 was never load-tested, so its capacity at 1,000 conversations a day is unknown.", "",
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
