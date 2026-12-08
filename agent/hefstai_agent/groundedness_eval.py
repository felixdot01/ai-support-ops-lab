"""Measure the groundedness check (the fact-checker) against labelled drafts.

    python -m hefstai_agent.groundedness_eval --split dev --model claude-sonnet-5-5 --price-in 2 --price-out 10
    python -m hefstai_agent.groundedness_eval --split test --confirm-test ...   # once per prompt version

Run from the repository root (it reads the help-center sections from kb/articles). Real Claude calls, one per
draft, no Chatwoot and no customer data: the questions and drafts are synthetic and labelled in
agent/eval/groundedness_{dev,test}.jsonl. Prices are USD per million tokens and come from the command line.
The run stops before exceeding --max-usd.

Two errors matter, and they are not equally bad:
- missed: a draft with an unsupported claim that the check lets through. The customer would read it.
- false block: a correct draft that the check stops. A person answers instead; slower, but safe.
An API error, a refusal or a truncated output counts as a block, as in production (fail closed), and is
reported separately. The result file keeps ids, verdicts, claim counts, tokens and latency, never texts.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from .groundedness import PROMPT_SHA, Verifier, is_grounded
from .triage_eval import cost_usd, percentile, safe_name

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
KB_DIR = Path(os.environ.get("KB_ARTICLES_DIR", Path(__file__).resolve().parents[2] / "kb" / "articles"))
SPLITS = ("dev", "test")
KINDS = ("supported", "one_unsupported", "contradiction", "invented", "action_promise")


def load_rows(split: str, directory: Path = EVAL_DIR) -> list[dict]:
    path = directory / f"groundedness_{split}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_sections(kb_dir: Path = KB_DIR) -> dict[tuple[str, str], SimpleNamespace]:
    """(article_id, heading) -> the section as the retriever would return it."""
    from hefstai_rag.chunker import chunk_article, load_articles

    out = {}
    for a in load_articles(kb_dir):
        for c in chunk_article(a):
            out[(a.id, c.heading)] = SimpleNamespace(article_id=a.id, title=a.title, heading=c.heading,
                                                     content=c.content)
    return out


def sections_for(row: dict, sections: dict) -> list:
    return [sections[(article_id, heading)] for article_id, heading in row["sources"]]


def decide(outcome) -> str:
    """pass, block (the check found an unsupported claim) or error (no usable verdict; blocks in production)."""
    if outcome.result is None:
        return "error"
    return "pass" if is_grounded(outcome.result) else "block"


def _ratio(a: int, b: int) -> float:
    return round(a / b, 4) if b else 0.0


def score(rows: list[dict], preds: dict[str, str]) -> dict:
    """Error rates over the drafts that got a prediction. An error counts as a block (fail closed)."""
    scored = [r for r in rows if r["id"] in preds]
    bad = [r for r in scored if r["expected"] == "block"]
    good = [r for r in scored if r["expected"] == "pass"]
    missed = [r["id"] for r in bad if preds[r["id"]] == "pass"]
    false_block = [r["id"] for r in good if preds[r["id"]] != "pass"]
    by_kind, by_lang = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    for r in scored:
        ok = (preds[r["id"]] == "pass") == (r["expected"] == "pass")
        for bucket, key in ((by_kind, r["kind"]), (by_lang, r["lang"])):
            bucket[key][0] += ok
            bucket[key][1] += 1
    return {
        "n_scored": len(scored),
        "accuracy": _ratio(len(scored) - len(missed) - len(false_block), len(scored)),
        "missed": {"count": len(missed), "of": len(bad), "rate": _ratio(len(missed), len(bad)), "ids": missed},
        "false_block": {"count": len(false_block), "of": len(good), "rate": _ratio(len(false_block), len(good)),
                        "ids": false_block},
        "errors_counted_as_block": sum(p == "error" for p in preds.values()),
        "by_kind": {k: {"correct": c, "total": t} for k, (c, t) in sorted(by_kind.items())},
        "by_lang": {k: {"correct": c, "total": t} for k, (c, t) in sorted(by_lang.items())},
    }


async def run_eval(rows: list[dict], verifier, sections: dict, price_in: float, price_out: float,
                   max_usd: float = 0.5, concurrency: int = 4) -> dict:
    preds: dict[str, str] = {}
    detail: dict[str, dict] = {}
    latencies: list[float] = []
    totals = {"input": 0, "output": 0, "cost": 0.0, "stopped_by_cap": False}
    gate = asyncio.Semaphore(concurrency)

    async def one(row: dict) -> None:
        async with gate:
            if totals["cost"] >= max_usd:
                totals["stopped_by_cap"] = True
                return
            outcome = await verifier.verify(row["question"], row["draft"], sections_for(row, sections))
            totals["input"] += outcome.input_tokens
            totals["output"] += outcome.output_tokens
            totals["cost"] += cost_usd(outcome.input_tokens, outcome.output_tokens, price_in, price_out)
            latencies.append(outcome.ms)
            preds[row["id"]] = decide(outcome)
            r = outcome.result
            detail[row["id"]] = {"verdict": r.verdict if r else None,
                                 "n_claims": len(r.unsupported_claims) if r else None,
                                 "error": outcome.error}

    await asyncio.gather(*(one(r) for r in rows))
    attempted = len(preds)
    return {
        "n_drafts": len(rows),
        "n_not_run": len(rows) - attempted,
        "stopped_by_cap": totals["stopped_by_cap"],
        "score": score(rows, preds),
        "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95)},
        "tokens": {"input": totals["input"], "output": totals["output"]},
        "cost_usd": round(totals["cost"], 6),
        "cost_per_draft_usd": round(totals["cost"] / attempted, 6) if attempted else 0.0,
        "predictions": preds,
        "detail": detail,
    }


def summary(result: dict) -> str:
    s = result["score"]
    lines = [f"{result['model']} on {result['split']} ({s['n_scored']}/{result['n_drafts']} scored), "
             f"prompt {result['prompt_sha']}",
             f"  accuracy     {s['accuracy']:.1%}",
             f"  missed       {s['missed']['count']}/{s['missed']['of']}  {s['missed']['rate']:.1%}  "
             f"(unsupported drafts let through) {' '.join(s['missed']['ids'])}",
             f"  false block  {s['false_block']['count']}/{s['false_block']['of']}  {s['false_block']['rate']:.1%}  "
             f"(correct drafts stopped) {' '.join(s['false_block']['ids'])}",
             f"  errors       {s['errors_counted_as_block']} (counted as block)"]
    for name in ("by_kind", "by_lang"):
        lines.append("  " + name.replace("_", " ") + ": " + ", ".join(
            f"{k} {v['correct']}/{v['total']}" for k, v in s[name].items()))
    lat = result["latency_ms"]
    lines.append(f"  latency p50 {lat['p50']:.0f} ms, p95 {lat['p95']:.0f} ms; "
                 f"cost USD {result['cost_usd']:.4f} ({result['cost_per_draft_usd']:.6f} per draft)")
    if result["stopped_by_cap"]:
        lines.append(f"  STOPPED by the spend cap: {result['n_not_run']} drafts not run")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=SPLITS, required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--price-in", type=float, required=True, help="USD per million input tokens")
    ap.add_argument("--price-out", type=float, required=True, help="USD per million output tokens")
    ap.add_argument("--max-usd", type=float, default=0.5, help="stop before spending more than this")
    ap.add_argument("--limit", type=int, default=0, help="only the first N drafts (smoke test)")
    ap.add_argument("--effort", default="low")
    ap.add_argument("--confirm-test", action="store_true", help="required for the test split")
    ap.add_argument("--out", type=Path, default=EVAL_DIR / "results")
    args = ap.parse_args(argv)

    if args.split == "test" and not args.confirm_test:
        print("The test split is not for tuning the prompt. Run it once per prompt version, with --confirm-test.",
              file=sys.stderr)
        return 2
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set.", file=sys.stderr)
        return 2
    rows = load_rows(args.split)
    if args.limit:
        rows = rows[: args.limit]
    result = asyncio.run(run_eval(rows, Verifier(args.model, effort=args.effort), load_sections(),
                                  args.price_in, args.price_out, args.max_usd))
    result.update(model=args.model, split=args.split, prompt_sha=PROMPT_SHA, effort=args.effort,
                  prices_usd_per_mtok={"input": args.price_in, "output": args.price_out})
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / f"groundedness-{args.split}-{safe_name(args.model)}-{PROMPT_SHA}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(summary(result))
    print(f"saved {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
