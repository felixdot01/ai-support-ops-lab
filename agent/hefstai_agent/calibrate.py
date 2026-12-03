"""Pick MIN_SIMILARITY from data instead of guessing.

    python -m hefstai_agent.calibrate

Runs only retrieval (no Claude calls, no cost). For each candidate threshold it
shows how many in-scope questions (rag/eval/retrieval_queries.jsonl) would still
reach the model with the right article on top, and how many out-of-scope
questions (agent/eval/out_of_scope.jsonl) would be handed to a human.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = [round(0.20 + 0.02 * i, 2) for i in range(21)]  # 0.20 .. 0.60


def _load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _find(*relative: str) -> Path:
    for base in (HERE.parent, HERE.parent.parent, Path.cwd()):
        for rel in relative:
            p = base / rel
            if p.exists():
                return p
    raise SystemExit(f"cannot find {relative}")


def main() -> None:
    from hefstai_rag.search import retrieve

    if not os.environ.get("KB_DATABASE_URL") and os.environ.get("KB_DB_PASSWORD"):
        os.environ["KB_DATABASE_URL"] = f"postgresql://kb_app:{os.environ['KB_DB_PASSWORD']}@127.0.0.1:5432/hefstai_kb"

    in_scope = _load(_find("eval/retrieval_queries.jsonl", "rag/eval/retrieval_queries.jsonl"))
    out_scope = _load(_find("eval/out_of_scope.jsonl", "agent/eval/out_of_scope.jsonl"))

    inside = []  # (top similarity, right article on top)
    for q in in_scope:
        hits = retrieve(q["q"], 1)
        inside.append((hits[0].similarity, hits[0].article_id in q["expected"]))
    outside = [retrieve(q["q"], 1)[0].similarity for q in out_scope]

    print(f"in-scope: {len(inside)} questions, top similarity "
          f"min {min(s for s, _ in inside):.3f} / median {sorted(s for s, _ in inside)[len(inside)//2]:.3f}")
    print(f"out-of-scope: {len(outside)} questions, top similarity "
          f"max {max(outside):.3f} / median {sorted(outside)[len(outside)//2]:.3f}\n")
    print("threshold  in-scope answered (right article)  out-of-scope escalated")
    best = None
    for t in CANDIDATES:
        kept = sum(1 for s, ok in inside if s >= t and ok)
        blocked = sum(1 for s in outside if s < t)
        print(f"  {t:.2f}     {kept:2d}/{len(inside)}                         {blocked:2d}/{len(outside)}")
        score = kept / len(inside) + blocked / len(outside)
        if best is None or score > best[0]:
            best = (score, t, kept, blocked)
    _, t, kept, blocked = best
    print(f"\nsuggested MIN_SIMILARITY={t:.2f} ({kept}/{len(inside)} in-scope kept, {blocked}/{len(outside)} out-of-scope escalated)")


if __name__ == "__main__":
    main()
