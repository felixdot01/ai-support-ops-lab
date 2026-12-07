"""Ask the index a question from the command line.

    python -m hefstai_rag.search "how do I get a refund?"
    python -m hefstai_rag.search -k 3 "quanto custa o plano pro?"
"""
from __future__ import annotations

import argparse

from . import db
from .config import load_settings
from .embedder import get_embedder


def retrieve(question: str, k: int = 5) -> list[db.SearchHit]:
    """Entry point the agent service (Lab 2, step 3) will reuse."""
    s = load_settings()
    embedder = get_embedder(s.embedding_model, s.model_cache_dir)
    with db.connect(s.database_url) as conn:
        return db.search(conn, embedder.embed_query(question), k)


def retrieve_hybrid(question: str, k: int = 5) -> list[db.SearchHit]:
    """Vector + keyword search fused with reciprocal rank fusion (Lab 4)."""
    s = load_settings()
    embedder = get_embedder(s.embedding_model, s.model_cache_dir)
    with db.connect(s.database_url) as conn:
        return db.hybrid_search(conn, question, embedder.embed_query(question), k)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--hybrid", action="store_true", help="vector + keyword search (RRF)")
    args = parser.parse_args()
    for i, h in enumerate((retrieve_hybrid if args.hybrid else retrieve)(args.question, args.k), 1):
        flag = "  [sensitive]" if h.sensitive else ""
        flag += f"  [{h.found_by}, rrf {h.rrf_score}]" if args.hybrid else ""
        print(f"{i}. {h.similarity:.3f}  {h.title} > {h.heading}  ({h.source_path}){flag}")
        preview = " ".join(h.content.split())[:160]
        print(f"   {preview}...")


if __name__ == "__main__":
    main()
