"""Index the knowledge base into pgvector.

    python -m hefstai_rag.ingest              # index new and changed articles
    python -m hefstai_rag.ingest --dry-run    # show the chunks, touch nothing
    python -m hefstai_rag.ingest --rebuild    # drop the tables and index everything again

Idempotent: an article is re-embedded only when its file, the embedding model
or the chunk settings change. Articles removed from disk are removed from the index.
"""
from __future__ import annotations

import argparse
import hashlib
import time

from .chunker import chunk_article, load_articles
from .config import load_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print chunks; no model, no database")
    parser.add_argument("--rebuild", action="store_true", help="drop and recreate the tables first")
    args = parser.parse_args()

    if args.dry_run:
        import os

        articles_dir = os.environ.get("KB_ARTICLES_DIR", "../kb/articles")
        articles = load_articles(articles_dir)
        total = 0
        for a in articles:
            chunks = chunk_article(a)
            total += len(chunks)
            print(f"{a.id}: {len(chunks)} chunks{'  [sensitive]' if a.sensitive else ''}")
            for c in chunks:
                print(f"   #{c.chunk_index} {c.heading} ({len(c.embed_text)} chars)")
        print(f"\n{len(articles)} articles, {total} chunks")
        return

    from . import db
    from .embedder import get_embedder

    s = load_settings()
    articles = load_articles(s.articles_dir)

    t0 = time.time()
    embedder = get_embedder(s.embedding_model, s.model_cache_dir)
    print(f"model {embedder.model_name} (dim {embedder.dim}) loaded in {time.time() - t0:.1f}s")

    conn = db.connect(s.database_url)
    if args.rebuild:
        db.drop_schema(conn)
        print("tables dropped")
    db.ensure_schema(conn, embedder.dim)

    settings_tag = f"{embedder.model_name}|{s.chunk_max_chars}|{s.chunk_overlap_chars}"
    existing = db.indexed_hashes(conn)
    added = updated = unchanged = 0
    t0 = time.time()
    for a in articles:
        h = hashlib.sha256(f"{a.content_hash}|{settings_tag}".encode()).hexdigest()
        if existing.get(a.id) == h:
            unchanged += 1
            continue
        chunks = chunk_article(a, s.chunk_max_chars, s.chunk_overlap_chars)
        vectors = embedder.embed_documents([(a.title, c.embed_text) for c in chunks])
        db.upsert_article(conn, a, h, chunks, vectors, embedder.model_name)
        if a.id in existing:
            updated += 1
        else:
            added += 1
        print(f"  indexed {a.id} ({len(chunks)} chunks)")

    removed = sorted(set(existing) - {a.id for a in articles})
    if removed:
        db.delete_articles(conn, removed)

    n_chunks = conn.execute("SELECT count(*) FROM kb_chunks").fetchone()[0]
    print(
        f"done in {time.time() - t0:.1f}s: {added} added, {updated} updated, "
        f"{unchanged} unchanged, {len(removed)} removed; {n_chunks} chunks in the index"
    )
    conn.close()


if __name__ == "__main__":
    main()
