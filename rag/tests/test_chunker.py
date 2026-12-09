from pathlib import Path

from hefstai_rag.chunker import _split_long, chunk_article, load_articles

ARTICLES = Path(__file__).resolve().parents[2] / "kb" / "articles"


def test_all_articles_parse_with_unique_ids():
    articles = load_articles(ARTICLES)
    assert 15 <= len(articles) <= 21
    assert len({a.id for a in articles}) == len(articles)
    assert {a.category for a in articles} <= {"faq", "policy", "plans", "troubleshooting"}


def test_sensitive_topics_are_flagged():
    sensitive = {a.id for a in load_articles(ARTICLES) if a.sensitive}
    assert {"billing-problems", "refund-policy", "security-overview", "two-factor-authentication"} <= sensitive
    # payment methods, invoices and VAT are billing rules the assistant can explain (Lab 8)
    assert "billing-and-invoices" not in sensitive


def test_chunks_follow_sections_and_carry_a_header():
    refund = next(a for a in load_articles(ARTICLES) if a.id == "refund-policy")
    chunks = chunk_article(refund)
    headings = [c.heading for c in chunks]
    assert headings[0] == "14-day refund on your first payment"
    assert "How to ask for a refund" in headings
    assert all(c.embed_text.startswith("Refund policy > ") for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


def test_long_section_is_split_with_overlap():
    blocks = [f"Paragraph {i}. " + "word " * 40 for i in range(6)]
    pieces = _split_long("\n\n".join(blocks), max_chars=500, overlap_chars=300)
    assert len(pieces) > 1
    assert all(len(p) <= 700 for p in pieces)
    assert pieces[1].startswith(pieces[0].split("\n\n")[-1])  # previous block repeated


def test_table_is_never_cut():
    table = "\n".join(["| a | b |", "|---|---|"] + [f"| row {i} | value {i} |" for i in range(80)])
    pieces = _split_long(table, max_chars=300, overlap_chars=50)
    assert pieces == [table]
