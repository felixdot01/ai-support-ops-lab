"""Hybrid search pieces that need no database: query building and reciprocal rank fusion."""
from hefstai_rag.db import SearchHit, keyword_query, rrf_merge


def hit(cid, sim=0.5):
    return SearchHit(f"a{cid}", f"Title {cid}", "h", "c", False, f"{cid}.md", sim, chunk_id=cid)


def test_keyword_query_strips_accents_and_syntax():
    assert keyword_query("Como coloco o CNPJ na fatura?") == "como | coloco | cnpj | na | fatura"
    assert keyword_query("refund'; DROP TABLE kb_chunks; --") == "refund | drop | table | kb | chunks"
    assert keyword_query("a & b | !c :* (x)") == ""  # single characters are dropped
    assert keyword_query("!!! ???") == ""


def test_keyword_query_dedupes_and_caps_terms():
    assert keyword_query("plan plan PLAN pro") == "plan | pro"
    assert len(keyword_query(" ".join(f"word{i}" for i in range(50))).split(" | ")) == 12


def test_rrf_rewards_chunks_found_by_both_legs():
    merged = rrf_merge([hit(1), hit(2), hit(3)], [hit(3), hit(4)], k=4)
    assert [h.chunk_id for h in merged] == [3, 1, 2, 4]
    assert merged[0].found_by == "both" and merged[0].chunk_id == 3
    assert {h.chunk_id: h.found_by for h in merged}[4] == "keyword"
    assert {h.chunk_id: h.found_by for h in merged}[1] == "vector"


def test_rrf_exact_scores_and_limit():
    merged = rrf_merge([hit(1), hit(2)], [hit(2), hit(1)], k=1, rrf_k=60)
    assert len(merged) == 1
    assert merged[0].rrf_score == round(1 / 61 + 1 / 62, 6)


def test_rrf_keeps_cosine_similarity_of_the_hit():
    merged = rrf_merge([hit(1, 0.7)], [hit(2, 0.2)], k=2)
    assert {h.chunk_id: h.similarity for h in merged} == {1: 0.7, 2: 0.2}


def test_rrf_with_one_empty_leg_is_the_other_leg():
    assert [h.chunk_id for h in rrf_merge([hit(1), hit(2)], [], k=5)] == [1, 2]
    assert [h.chunk_id for h in rrf_merge([], [hit(7)], k=5)] == [7]
    assert rrf_merge([], [], k=5) == []
