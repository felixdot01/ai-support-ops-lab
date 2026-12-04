"""Measure the triage classifier against labelled tickets.

    python -m hefstai_agent.triage_eval --split dev --model claude-haiku-5-5 --price-in 0.10 --price-out 0.50
    python -m hefstai_agent.triage_eval --split test --confirm-test ...   # the test split: run it once per model

Real Claude calls, one per ticket, no Chatwoot. Prices are USD per million tokens and come from the
command line (check the current price list; nothing is hard-coded). The run stops before exceeding
--max-usd. The result file keeps ids, predictions, tokens and latency, never ticket texts.
The prompt hash is stored with each result, so a test run can be shown to use the same prompt as
the last development run.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .triage import PROMPT_SHA, TRIAGE_FIELDS, Triager

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
SPLITS = ("dev", "test")


def load_rows(split: str, directory: Path = EVAL_DIR) -> list[dict]:
    path = directory / f"triage_{split}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def field_accuracy(rows: list[dict], preds: dict[str, dict]) -> dict[str, dict]:
    """Per-field accuracy over tickets that got a prediction, plus exact match on all fields."""
    scored = [r for r in rows if r["id"] in preds]
    out = {}
    for name in TRIAGE_FIELDS:
        correct = sum(preds[r["id"]][name] == r["expected"][name] for r in scored)
        out[name] = {"correct": correct, "total": len(scored), "accuracy": _ratio(correct, len(scored))}
    exact = sum(all(preds[r["id"]][n] == r["expected"][n] for n in TRIAGE_FIELDS) for r in scored)
    out["all_fields"] = {"correct": exact, "total": len(scored), "accuracy": _ratio(exact, len(scored))}
    return out


def confusion(rows: list[dict], preds: dict[str, dict], name: str) -> dict[str, dict[str, int]]:
    """matrix[expected][predicted] = count."""
    matrix: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if r["id"] in preds:
            matrix[r["expected"][name]][preds[r["id"]][name]] += 1
    return {e: dict(sorted(c.items())) for e, c in sorted(matrix.items())}


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def cost_usd(input_tokens: int, output_tokens: int, price_in: float, price_out: float) -> float:
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def _ratio(a: int, b: int) -> float:
    return round(a / b, 4) if b else 0.0


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")


async def run_eval(rows: list[dict], triager, price_in: float, price_out: float,
                   max_usd: float = 1.0, concurrency: int = 4) -> dict:
    preds: dict[str, dict] = {}
    errors: dict[str, str] = {}
    latencies: list[float] = []
    totals = {"input": 0, "output": 0, "cost": 0.0, "stopped_by_cap": False}
    gate = asyncio.Semaphore(concurrency)

    async def one(row: dict) -> None:
        async with gate:
            if totals["cost"] >= max_usd:
                totals["stopped_by_cap"] = True
                return
            outcome = await triager.classify(row["text"])
            totals["input"] += outcome.input_tokens
            totals["output"] += outcome.output_tokens
            totals["cost"] += cost_usd(outcome.input_tokens, outcome.output_tokens, price_in, price_out)
            latencies.append(outcome.ms)
            if outcome.result is None:
                errors[row["id"]] = outcome.error or "unknown"
            else:
                preds[row["id"]] = outcome.result.model_dump()

    await asyncio.gather(*(one(r) for r in rows))
    attempted = len(preds) + len(errors)
    return {
        "n_tickets": len(rows),
        "n_scored": len(preds),
        "n_errors": len(errors),
        "n_not_run": len(rows) - attempted,
        "stopped_by_cap": totals["stopped_by_cap"],
        "accuracy": field_accuracy(rows, preds),
        "confusion": {name: confusion(rows, preds, name) for name in ("team", "urgency", "category")},
        "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95)},
        "tokens": {"input": totals["input"], "output": totals["output"]},
        "cost_usd": round(totals["cost"], 6),
        "cost_per_ticket_usd": round(totals["cost"] / attempted, 6) if attempted else 0.0,
        "errors": errors,
        "predictions": preds,
    }


def summary(result: dict) -> str:
    lines = [f"{result['model']} on {result['split']} ({result['n_scored']}/{result['n_tickets']} scored, "
             f"{result['n_errors']} errors), prompt {result['prompt_sha']}"]
    for name, a in result["accuracy"].items():
        lines.append(f"  {name:<12} {a['correct']}/{a['total']}  {a['accuracy']:.1%}")
    lat = result["latency_ms"]
    lines.append(f"  latency p50 {lat['p50']:.0f} ms, p95 {lat['p95']:.0f} ms; "
                 f"cost USD {result['cost_usd']:.4f} ({result['cost_per_ticket_usd']:.6f} per ticket)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=SPLITS, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--price-in", type=float, required=True, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, required=True, help="USD per million output tokens")
    ap.add_argument("--max-usd", type=float, default=1.0, help="stop before spending more than this")
    ap.add_argument("--limit", type=int, default=0, help="only the first N tickets (smoke test)")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--confirm-test", action="store_true", help="required for the test split")
    ap.add_argument("--out", type=Path, default=EVAL_DIR / "results")
    args = ap.parse_args(argv)

    if args.split == "test" and not args.confirm_test:
        print("The test split is not for tuning the prompt. Run it once per model, with --confirm-test.",
              file=sys.stderr)
        return 2
    rows = load_rows(args.split)
    if args.limit:
        rows = rows[: args.limit]
    result = asyncio.run(run_eval(rows, Triager(args.model, effort=args.effort), args.price_in, args.price_out,
                                  args.max_usd))
    result.update(model=args.model, split=args.split, prompt_sha=PROMPT_SHA,
                  prices_usd_per_mtok={"input": args.price_in, "output": args.price_out})
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"triage-{args.split}-{safe_name(args.model)}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(summary(result))
    print(f"saved {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
