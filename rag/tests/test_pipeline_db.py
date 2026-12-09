"""End-to-end ingest and search against a real Postgres with pgvector.

Uses a fake bag-of-words embedder so it needs no model download. Runs only when
KB_TEST_DATABASE_URL points to a throwaway database.
"""
import hashlib
import os
import re
import shutil
import sys

import numpy as np
import pytest

from hefstai_rag import db, ingest

URL = os.environ.get("KB_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="KB_TEST_DATABASE_URL not set")


class FakeEmbedder:
    model_name = "fake-bow-256"
    dim = 256

    def _vec(self, text):
        v = np.zeros(self.dim)
        for w in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
        return (v / (np.linalg.norm(v) or 1)).tolist()

    def embed_documents(self, docs):
        return [self._vec(t + " " + x) for t, x in docs]

    def embed_query(self, text):
        return self._vec(text)


@pytest.fixture
def env(monkeypatch, tmp_path):
    src = os.path.join(os.path.dirname(__file__), "..", "..", "kb", "articles")
    shutil.copytree(src, tmp_path, dirs_exist_ok=True)
    monkeypatch.setenv("KB_DATABASE_URL", URL)
    monkeypatch.setenv("KB_ARTICLES_DIR", str(tmp_path))
    monkeypatch.setattr("hefstai_rag.embedder.get_embedder", lambda *a, **k: FakeEmbedder())
    conn = db.connect(URL)
    db.drop_schema(conn)
    yield tmp_path, conn
    conn.close()


def run_ingest(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["ingest", *args])
    ingest.main()


def test_ingest_search_update_delete(env, monkeypatch, capsys):
    articles_dir, conn = env

    run_ingest(monkeypatch)
    assert "31 added" in capsys.readouterr().out
    n_chunks = conn.execute("SELECT count(*) FROM kb_chunks").fetchone()[0]
    assert n_chunks > 60

    hits = db.search(conn, FakeEmbedder().embed_query("refund within 14 days of your first payment"), k=3)
    assert hits[0].article_id == "refund-policy"
    assert hits[0].sensitive is True
    assert 0 < hits[0].similarity <= 1

    # second run: nothing changes
    run_ingest(monkeypatch)
    assert "0 added, 0 updated, 31 unchanged, 0 removed" in capsys.readouterr().out

    # edit one article, delete another together with its Portuguese translation
    p = articles_dir / "19-supported-languages-and-browsers.md"
    p.write_text(p.read_text() + "\n## Linux\n\nHefstai works on Linux in Chrome and Firefox.\n")
    (articles_dir / "18-slow-or-failed-generations.md").unlink()
    (articles_dir / "pt" / "18-geracoes-lentas-ou-com-falha.md").unlink()
    run_ingest(monkeypatch)
    out = capsys.readouterr().out
    assert "0 added, 1 updated, 28 unchanged, 2 removed" in out
    assert conn.execute(
        "SELECT count(*) FROM kb_chunks WHERE article_id LIKE 'slow-or-failed-generations%'"
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT count(*) FROM kb_chunks WHERE heading = 'Linux'"
    ).fetchone()[0] == 1

    # the HNSW index exists
    assert conn.execute(
        "SELECT count(*) FROM pg_indexes WHERE indexname = 'kb_chunks_embedding_hnsw'"
    ).fetchone()[0] == 1


def test_dimension_mismatch_is_refused(env):
    _, conn = env
    db.ensure_schema(conn, 256)
    with pytest.raises(SystemExit, match="--rebuild"):
        db.ensure_schema(conn, 768)


def test_hybrid_search_finds_exact_terms_and_keeps_cosine(env, monkeypatch):
    _, conn = env
    run_ingest(monkeypatch)
    emb = FakeEmbedder()
    assert conn.execute("SELECT count(*) FROM kb_chunks WHERE tsv IS NOT NULL").fetchone()[0] > 60
    assert conn.execute(
        "SELECT count(*) FROM pg_indexes WHERE indexname = 'kb_chunks_tsv_gin'"
    ).fetchone()[0] == 1

    question = "refund within 14 days of your first payment"
    keyword = db.keyword_search(conn, question, emb.embed_query(question), 10)
    assert keyword and keyword[0].article_id == "refund-policy"
    assert all(0 <= h.similarity <= 1 for h in keyword)

    hybrid = db.hybrid_search(conn, question, emb.embed_query(question), k=5)
    assert hybrid[0].article_id == "refund-policy" and hybrid[0].found_by == "both"
    assert len(hybrid) <= 5

    # hostile text never breaks the query
    assert db.hybrid_search(conn, "'; DROP TABLE kb_chunks; -- & | ! :*", emb.embed_query("x"), k=3) is not None
    assert conn.execute("SELECT count(*) FROM kb_chunks").fetchone()[0] > 60


def test_check_reports_an_edited_article_until_ingest_runs(env, monkeypatch, capsys):
    """Lab 7, incident "outdated article": the index is behind the file until ingest runs again."""
    articles_dir, _ = env
    monkeypatch.setenv("EMBEDDING_MODEL", FakeEmbedder().model_name)
    with pytest.raises(SystemExit) as empty:
        run_ingest(monkeypatch, "--check")
    assert empty.value.code == 1 and "missing" in capsys.readouterr().out

    run_ingest(monkeypatch)
    with pytest.raises(SystemExit) as ok:
        run_ingest(monkeypatch, "--check")
    assert ok.value.code == 0 and "index in sync: 31 articles" in capsys.readouterr().out

    p = articles_dir / "02-plans-and-pricing.md"
    p.write_text(p.read_text().replace("EUR 19 |", "EUR 21 |"))
    with pytest.raises(SystemExit) as stale:
        run_ingest(monkeypatch, "--check")
    assert stale.value.code == 1 and "changed: plans-and-pricing" in capsys.readouterr().out
