"""pgvector storage for articles and chunks."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from .chunker import Article, Chunk


def connect(database_url: str) -> psycopg.Connection:
    # autocommit: every write below runs inside an explicit conn.transaction() block
    conn = psycopg.connect(database_url, autocommit=True)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")  # no-op when already created by the admin script
    register_vector(conn)
    return conn


def table_exists(conn: psycopg.Connection, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{name}",)).fetchone()[0]


def ensure_schema(conn: psycopg.Connection, dim: int) -> None:
    """Create tables if missing. Refuse to mix embedding sizes in one table."""
    with conn.transaction():
        _create_tables(conn, dim)
    row = conn.execute(
        "SELECT atttypmod FROM pg_attribute "
        "WHERE attrelid = 'kb_chunks'::regclass AND attname = 'embedding'"
    ).fetchone()
    if row and row[0] != dim:
        raise SystemExit(
            f"kb_chunks.embedding has dimension {row[0]} but the model gives {dim}. "
            "Run the ingest with --rebuild to recreate the tables for the new model."
        )


def _create_tables(conn: psycopg.Connection, dim: int) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kb_articles (
            id            text PRIMARY KEY,
            title         text NOT NULL,
            category      text NOT NULL,
            tags          text[] NOT NULL DEFAULT '{}',
            sensitive     boolean NOT NULL DEFAULT false,
            source_path   text NOT NULL,
            last_reviewed date,
            content_hash  text NOT NULL,   -- sha256 of the file + embedding settings
            indexed_at    timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS kb_chunks (
            id              bigserial PRIMARY KEY,
            article_id      text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
            chunk_index     int  NOT NULL,
            heading         text NOT NULL,
            content         text NOT NULL,
            embedding       vector({dim}) NOT NULL,
            embedding_model text NOT NULL,
            UNIQUE (article_id, chunk_index)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS kb_chunks_embedding_hnsw "
        "ON kb_chunks USING hnsw (embedding vector_cosine_ops)"
    )
    # Keyword leg of the hybrid search (Lab 4). Generated column: nothing to change in the ingest, and
    # existing databases get it on the next ensure_schema call. The articles are English, so 'english'.
    conn.execute(
        "ALTER TABLE kb_chunks ADD COLUMN IF NOT EXISTS tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || content)) STORED"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS kb_chunks_tsv_gin ON kb_chunks USING gin (tsv)")


def drop_schema(conn: psycopg.Connection) -> None:
    with conn.transaction():
        conn.execute("DROP TABLE IF EXISTS kb_chunks")
        conn.execute("DROP TABLE IF EXISTS kb_articles")


def indexed_hashes(conn: psycopg.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT id, content_hash FROM kb_articles").fetchall())


def upsert_article(
    conn: psycopg.Connection,
    article: Article,
    content_hash: str,
    chunks: list[Chunk],
    embeddings: list[list[float]],
    model_name: str,
) -> None:
    """Replace an article and all its chunks in one transaction."""
    with conn.transaction():
        conn.execute("DELETE FROM kb_articles WHERE id = %s", (article.id,))  # cascades to chunks
        conn.execute(
            """
            INSERT INTO kb_articles (id, title, category, tags, sensitive, source_path, last_reviewed, content_hash)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                article.id, article.title, article.category, article.tags, article.sensitive,
                article.source_path, article.last_reviewed, content_hash,
            ),
        )
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO kb_chunks (article_id, chunk_index, heading, content, embedding, embedding_model)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                [
                    (c.article_id, c.chunk_index, c.heading, c.content, np.asarray(emb, dtype=np.float32), model_name)
                    for c, emb in zip(chunks, embeddings, strict=True)
                ],
            )


def delete_articles(conn: psycopg.Connection, ids: list[str]) -> None:
    with conn.transaction():
        conn.execute("DELETE FROM kb_articles WHERE id = ANY(%s)", (ids,))


@dataclass
class SearchHit:
    article_id: str
    title: str
    heading: str
    content: str
    sensitive: bool
    source_path: str
    similarity: float  # cosine similarity, 1.0 = identical direction (always the cosine, also for hybrid hits)
    chunk_id: int = 0
    rrf_score: float = 0.0  # hybrid only: reciprocal rank fusion score
    found_by: str = "vector"  # "vector", "keyword" or "both"


def search(conn: psycopg.Connection, query_embedding: list[float], k: int = 5) -> list[SearchHit]:
    vec = np.asarray(query_embedding, dtype=np.float32)
    rows = conn.execute(
        """
        SELECT c.article_id, a.title, c.heading, c.content, a.sensitive, a.source_path,
               1 - (c.embedding <=> %s) AS similarity, c.id
        FROM kb_chunks c
        JOIN kb_articles a ON a.id = c.article_id
        ORDER BY c.embedding <=> %s
        LIMIT %s
        """,
        (vec, vec, k),
    ).fetchall()
    return [SearchHit(*r) for r in rows]


_WORD = re.compile(r"[a-z0-9]{2,}")


def keyword_query(text: str, max_terms: int = 12) -> str:
    """Turn free text into a to_tsquery string: accents removed, only [a-z0-9] terms joined with OR.
    Nothing from the customer reaches the SQL parser as syntax, and the value is also passed as a parameter."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    terms = list(dict.fromkeys(_WORD.findall(plain)))[:max_terms]
    return " | ".join(terms)


def keyword_search(conn: psycopg.Connection, query: str, query_embedding: list[float], k: int = 20) -> list[SearchHit]:
    """Full-text search on kb_chunks.tsv ranked by ts_rank_cd. The similarity field still holds the cosine
    to the query embedding, so the agent's confidence threshold means the same thing for every hit."""
    q = keyword_query(query)
    if not q:
        return []
    vec = np.asarray(query_embedding, dtype=np.float32)
    rows = conn.execute(
        """
        SELECT c.article_id, a.title, c.heading, c.content, a.sensitive, a.source_path,
               1 - (c.embedding <=> %s) AS similarity, c.id
        FROM kb_chunks c
        JOIN kb_articles a ON a.id = c.article_id
        WHERE c.tsv @@ to_tsquery('english', %s)
        ORDER BY ts_rank_cd(c.tsv, to_tsquery('english', %s)) DESC, c.id
        LIMIT %s
        """,
        (vec, q, q, k),
    ).fetchall()
    return [SearchHit(*r, found_by="keyword") for r in rows]


def rrf_merge(vector_hits: list[SearchHit], keyword_hits: list[SearchHit], k: int = 5, rrf_k: int = 60) -> list[SearchHit]:
    """Reciprocal rank fusion: score = sum of 1 / (rrf_k + rank) over the lists a chunk appears in.
    Needs no score calibration between cosine and ts_rank. Ties keep the vector order."""
    scores: dict[int, float] = {}
    by_id: dict[int, SearchHit] = {}
    legs: dict[int, set[str]] = {}
    for name, hits in (("vector", vector_hits), ("keyword", keyword_hits)):
        for rank, h in enumerate(hits, start=1):
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
            by_id.setdefault(h.chunk_id, h)
            legs.setdefault(h.chunk_id, set()).add(name)
    order = sorted(scores, key=lambda cid: -scores[cid])  # stable: dict order = vector hits first
    return [
        replace(by_id[cid], rrf_score=round(scores[cid], 6), found_by="both" if len(legs[cid]) == 2 else next(iter(legs[cid])))
        for cid in order[:k]
    ]


def hybrid_search(conn: psycopg.Connection, query: str, query_embedding: list[float], k: int = 5, pool: int = 20) -> list[SearchHit]:
    return rrf_merge(search(conn, query_embedding, pool), keyword_search(conn, query, query_embedding, pool), k)
