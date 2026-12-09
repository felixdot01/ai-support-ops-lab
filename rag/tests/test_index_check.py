"""The index drift check behind `ingest --check` (Lab 7, incident "outdated article"). No database needed."""
from pathlib import Path

from hefstai_rag.chunker import load_articles
from hefstai_rag.ingest import article_hash, index_drift, settings_tag_for

KB = Path(__file__).resolve().parents[2] / "kb" / "articles"
TAG = settings_tag_for("google/embeddinggemma-300m", 1200, 150)


def copy_kb(tmp_path):
    for p in sorted(KB.glob("*.md")):
        (tmp_path / p.name).write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    return tmp_path


def indexed(articles, tag=TAG):
    return {a.id: article_hash(a, tag) for a in articles}


def test_in_sync(tmp_path):
    arts = load_articles(copy_kb(tmp_path))
    assert index_drift(arts, indexed(arts), TAG) == {"changed": [], "missing": [], "removed": []}


def test_edited_article_is_reported_until_it_is_indexed_again(tmp_path):
    kb = copy_kb(tmp_path)
    index = indexed(load_articles(kb))
    p = kb / "02-plans-and-pricing.md"
    p.write_text(p.read_text(encoding="utf-8").replace("EUR 19", "EUR 21"), encoding="utf-8")
    arts = load_articles(kb)
    assert index_drift(arts, index, TAG)["changed"] == ["plans-and-pricing"]
    assert index_drift(arts, indexed(arts), TAG)["changed"] == []


def test_new_and_deleted_articles(tmp_path):
    kb = copy_kb(tmp_path)
    index = indexed(load_articles(kb))
    (kb / "18-slow-or-failed-generations.md").unlink()
    index.pop("refund-policy")
    drift = index_drift(load_articles(kb), index, TAG)
    assert drift == {"changed": [], "missing": ["refund-policy"], "removed": ["slow-or-failed-generations"]}


def test_a_settings_change_makes_every_article_stale(tmp_path):
    arts = load_articles(copy_kb(tmp_path))
    drift = index_drift(arts, indexed(arts), settings_tag_for("google/embeddinggemma-300m", 800, 150))
    assert len(drift["changed"]) == len(arts)
