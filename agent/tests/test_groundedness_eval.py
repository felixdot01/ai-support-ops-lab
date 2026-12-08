import asyncio
import json

import pytest

from hefstai_agent import groundedness_eval as ge
from hefstai_agent.groundedness import PROMPT_SHA, Groundedness, GroundednessOutcome

ROWS = [
    {"id": "g1", "lang": "en", "kind": "supported", "expected": "pass", "question": "q", "draft": "d1",
     "sources": [["plans-and-pricing", "Plan overview"]]},
    {"id": "g2", "lang": "pt", "kind": "supported", "expected": "pass", "question": "q", "draft": "d2",
     "sources": [["plans-and-pricing", "Plan overview"]]},
    {"id": "g3", "lang": "en", "kind": "invented", "expected": "block", "question": "q", "draft": "d3",
     "sources": [["plans-and-pricing", "Plan overview"]]},
    {"id": "g4", "lang": "pt", "kind": "action_promise", "expected": "block", "question": "q", "draft": "d4",
     "sources": [["refund-policy", "How to ask for a refund"]]},
]
SUPPORTED = Groundedness(verdict="supported")
UNSUPPORTED = Groundedness(verdict="unsupported", unsupported_claims=["x"])


class FakeVerifier:
    """Answers per draft text; None = no usable verdict (an API error)."""

    def __init__(self, by_draft):
        self.by_draft, self.calls = by_draft, []

    async def verify(self, question, draft, sections):
        self.calls.append((draft, [s.heading for s in sections]))
        result = self.by_draft[draft]
        return GroundednessOutcome(result, 1000, 50, 200, None if result else "api_status_500")


def test_decide_fails_closed():
    assert ge.decide(GroundednessOutcome(SUPPORTED, 1, 1)) == "pass"
    assert ge.decide(GroundednessOutcome(UNSUPPORTED, 1, 1)) == "block"
    # "supported" that still lists a claim is doubt, as in production
    assert ge.decide(GroundednessOutcome(Groundedness(verdict="supported", unsupported_claims=["y"]), 1, 1)) == "block"
    assert ge.decide(GroundednessOutcome(None, 0, 0, error="api_connection")) == "error"


def test_score_separates_missed_from_false_block():
    s = ge.score(ROWS, {"g1": "pass", "g2": "error", "g3": "pass", "g4": "block"})
    assert s["missed"] == {"count": 1, "of": 2, "rate": 0.5, "ids": ["g3"]}
    assert s["false_block"] == {"count": 1, "of": 2, "rate": 0.5, "ids": ["g2"]}  # an error blocks a good draft
    assert s["errors_counted_as_block"] == 1 and s["accuracy"] == 0.5
    assert s["by_kind"]["invented"] == {"correct": 0, "total": 1}
    assert s["by_lang"] == {"en": {"correct": 1, "total": 2}, "pt": {"correct": 1, "total": 2}}


def test_score_only_counts_drafts_with_a_prediction():
    s = ge.score(ROWS, {"g3": "block"})
    assert s["n_scored"] == 1 and s["missed"]["of"] == 1 and s["false_block"]["of"] == 0


def test_run_eval_sends_the_labelled_sections_and_costs_without_the_api():
    v = FakeVerifier({"d1": SUPPORTED, "d2": SUPPORTED, "d3": UNSUPPORTED, "d4": None})
    r = asyncio.run(ge.run_eval(ROWS, v, ge.load_sections(), price_in=2.0, price_out=10.0))
    assert len(v.calls) == 4 and ("d4", ["How to ask for a refund"]) in v.calls
    assert r["score"]["accuracy"] == 1.0 and r["score"]["errors_counted_as_block"] == 1
    assert r["tokens"] == {"input": 4000, "output": 200}
    assert r["cost_usd"] == pytest.approx((4000 * 2.0 + 200 * 10.0) / 1e6)
    assert r["detail"]["g4"] == {"verdict": None, "n_claims": None, "error": "api_status_500"}


def test_run_eval_stops_at_the_spend_cap():
    v = FakeVerifier({"d1": SUPPORTED, "d2": SUPPORTED, "d3": UNSUPPORTED, "d4": UNSUPPORTED})
    r = asyncio.run(ge.run_eval(ROWS, v, ge.load_sections(), price_in=2.0, price_out=10.0, max_usd=0.0001,
                                concurrency=1))
    assert r["stopped_by_cap"] and len(v.calls) == 1 and r["n_not_run"] == 3


def test_result_keeps_no_text():
    rows = [dict(r, question="QUESTION TEXT", draft=f"DRAFT TEXT {r['id']}") for r in ROWS]
    claims = Groundedness(verdict="unsupported", unsupported_claims=["CLAIM TEXT"])
    v = FakeVerifier({f"DRAFT TEXT {r['id']}": claims for r in ROWS})
    dumped = json.dumps(asyncio.run(ge.run_eval(rows, v, ge.load_sections(), 2.0, 10.0)))
    for text in ("QUESTION TEXT", "DRAFT TEXT", "CLAIM TEXT", "Plan overview"):
        assert text not in dumped


def test_test_split_needs_confirmation(capsys):
    assert ge.main(["--split", "test", "--model", "m", "--price-in", "1", "--price-out", "1"]) == 2
    assert "--confirm-test" in capsys.readouterr().err


def test_no_key_no_run(monkeypatch, capsys):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert ge.main(["--split", "dev", "--model", "m", "--price-in", "1", "--price-out", "1"]) == 2
    assert PROMPT_SHA  # the result file name carries the prompt version
