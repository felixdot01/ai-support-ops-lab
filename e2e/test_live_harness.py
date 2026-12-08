"""Free checks of the paid live run's harness (no model is called)."""
from .support import article_hits, hit


def test_article_hits_give_every_section_up_to_k():
    hits = article_hits([("plans-and-pricing", 0.7), ("integrations", 0.5)], k=8)
    assert len(hits) == 8
    assert hits[0].content == hit("plans-and-pricing", 0.7).content
    assert {h.article_id for h in hits} == {"plans-and-pricing", "integrations"}
    assert "Plan overview" in [h.heading for h in hits]  # the section with the prices, missing from the first run


def test_article_hits_respect_k():
    assert len(article_hits([("plans-and-pricing", 0.7)], k=2)) == 2

