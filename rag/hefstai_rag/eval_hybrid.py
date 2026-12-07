"""Compare vector, keyword and hybrid retrieval on the retrieval question set (needs the indexed database).

    python -m hefstai_rag.eval_hybrid

Prints article-level hit@1 and hit@3 per language and the questions the hybrid search misses.
Free: local embeddings and Postgres only, no LLM calls.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import db
from .config import load_settings
from .embedder import get_embedder

QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "retrieval_queries.jsonl"


def top_articles(hits: list[db.SearchHit], n: int = 3) -> list[str]:
    return list(dict.fromkeys(h.article_id for h in hits))[:n]


def main() -> None:
    s = load_settings()
    embedder = get_embedder(s.embedding_model, s.model_cache_dir)
    questions = [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]
    stats: dict[tuple[str, str], list[int]] = {}
    misses = []
    with db.connect(s.database_url) as conn:
        for q in questions:
            vec = embedder.embed_query(q["q"])
            legs = {
                "vector": db.search(conn, vec, 10),
                "keyword": db.keyword_search(conn, q["q"], vec, 10),
                "hybrid": db.hybrid_search(conn, q["q"], vec, 10),
            }
            for mode, hits in legs.items():
                ranked = top_articles(hits)
                row = stats.setdefault((q["lang"], mode), [0, 0, 0])
                row[0] += 1
                row[1] += bool(ranked) and ranked[0] in q["expected"]
                row[2] += any(r in q["expected"] for r in ranked)
                if mode == "hybrid" and not (ranked and ranked[0] in q["expected"]):
                    misses.append(f'{q["q"]!r} -> {ranked}')
    print(f"{'lang':<5}{'mode':<9}{'n':>3}{'hit@1':>7}{'hit@3':>7}")
    for (lang, mode), (n, h1, h3) in sorted(stats.items()):
        print(f"{lang:<5}{mode:<9}{n:>3}{h1:>7}{h3:>7}")
    for m in misses:
        print("hybrid miss:", m)


if __name__ == "__main__":
    main()
