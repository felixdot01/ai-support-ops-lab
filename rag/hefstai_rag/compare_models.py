"""Compare embedding models on the retrieval question set, in memory (no database).

    python -m hefstai_rag.compare_models google/embeddinggemma-300m \
        sentence-transformers/paraphrase-multilingual-mpnet-base-v2

For each model: article-level hit@1 and hit@3 per language, load time, indexing
time, average query time and peak memory. Each model runs in its own process so
the memory numbers do not mix.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import resource
import sys
import time
from pathlib import Path

QUESTIONS = Path(__file__).resolve().parent.parent / "eval" / "retrieval_queries.jsonl"


def _run(model: str, out: "mp.Queue") -> None:
    import numpy as np

    from .chunker import chunk_article, load_articles
    from .embedder import Embedder

    articles = load_articles(os.environ.get("KB_ARTICLES_DIR", "../kb/articles"))
    title = {a.id: a.title for a in articles}
    chunks = [c for a in articles for c in chunk_article(a)]

    t = time.time()
    emb = Embedder(model, os.environ.get("MODEL_CACHE_DIR") or None)
    load_s = time.time() - t
    t = time.time()
    docs = np.array(emb.embed_documents([(title[c.article_id], c.embed_text) for c in chunks]))
    index_s = time.time() - t
    docs /= np.linalg.norm(docs, axis=1, keepdims=True)

    questions = [json.loads(line) for line in QUESTIONS.read_text().splitlines() if line.strip()]
    stats: dict[str, list[int]] = {}
    misses = []
    query_s = 0.0
    for q in questions:
        t = time.time()
        v = np.array(emb.embed_query(q["q"]))
        query_s += time.time() - t
        v /= np.linalg.norm(v)
        ranked: list[str] = []
        for i in np.argsort(-(docs @ v)):
            if chunks[i].article_id not in ranked:
                ranked.append(chunks[i].article_id)
            if len(ranked) == 3:
                break
        s = stats.setdefault(q["lang"], [0, 0, 0])
        s[0] += 1
        s[1] += ranked[0] in q["expected"]
        s[2] += any(r in q["expected"] for r in ranked)
        if ranked[0] not in q["expected"]:
            misses.append(f'{q["q"]!r} -> {ranked}')
    out.put(
        dict(
            model=model, dim=emb.dim, chunks=len(chunks), load_s=load_s, index_s=index_s,
            query_ms=1000 * query_s / len(questions),
            peak_mb=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            stats=stats, misses=misses,
        )
    )


def main() -> None:
    models = sys.argv[1:] or ["google/embeddinggemma-300m"]
    ctx = mp.get_context("spawn")
    for model in models:
        q = ctx.Queue()
        p = ctx.Process(target=_run, args=(model, q))
        p.start()
        p.join()
        if p.exitcode != 0:
            print(f"\n{model}: failed (exit code {p.exitcode})")
            continue
        r = q.get()
        print(f"\n{r['model']}  dim {r['dim']}")
        print(
            f"  load {r['load_s']:.1f}s, index {r['chunks']} chunks {r['index_s']:.1f}s, "
            f"query {r['query_ms']:.0f} ms, peak memory {r['peak_mb']:.0f} MB"
        )
        for lang, (n, h1, h3) in sorted(r["stats"].items()):
            print(f"  {lang}: hit@1 {h1}/{n} ({100 * h1 / n:.0f}%), hit@3 {h3}/{n} ({100 * h3 / n:.0f}%)")
        for m in r["misses"]:
            print(f"  miss: {m}")


if __name__ == "__main__":
    main()
