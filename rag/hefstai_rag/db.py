"""pgvector storage for articles and chunks."""
from __future__ import annotations

from dataclasses import dataclass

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
    similarity: float  # cosine similarity, 1.0 = identical direction


def search(conn: psycopg.Connection, query_embedding: list[float], k: int = 5) -> list[SearchHit]:
    vec = np.asarray(query_embedding, dtype=np.float32)
    rows = conn.execute(
        """
        SELECT c.article_id, a.title, c.heading, c.content, a.sensitive, a.source_path,
               1 - (c.embedding <=> %s) AS similarity
        FROM kb_chunks c
        JOIN kb_articles a ON a.id = c.article_id
        ORDER BY c.embedding <=> %s
        LIMIT %s
        """,
        (vec, vec, k),
    ).fetchall()
    return [SearchHit(*r) for r in rows]
