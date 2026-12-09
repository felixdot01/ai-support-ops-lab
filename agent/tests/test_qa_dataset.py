"""The frozen 100-ticket QA set (Lab 8): structure, consistency with the policy rules, and the freeze itself."""
import hashlib
import json
import os
import re
from pathlib import Path

from hefstai_agent.escalation import REASONS, triage_verdict
from hefstai_agent.policy import asks_for_human, reports_compromise
from hefstai_agent.triage import Triage

EVAL = Path(__file__).resolve().parents[1] / "eval"
KB = Path(os.environ.get("KB_ARTICLES_DIR", Path(__file__).resolve().parents[2] / "kb" / "articles"))
QA = EVAL / "qa_test.jsonl"

# The set is frozen: any change to qa_test.jsonl changes this hash. Change it only together with a new entry in
# the "QA set versions" list of agent/eval/LABELING.md, and never to fit a model's output.
FROZEN_SHA256 = "97c4a7b35c519898b7c45463162ab38697d91ce926151c34a55097ec068f459b"
FIELDS = {"id", "source", "lang", "text", "triage", "outcome", "reasons", "articles", "facts", "also_ok", "why",
          "reviewed"}


def rows():
    return [json.loads(line) for line in QA.read_text(encoding="utf-8").splitlines()]


def kb_ids():
    return {re.search(r"^id: (\S+)", p.read_text(encoding="utf-8"), re.M).group(1) for p in KB.glob("*.md")}


def test_the_set_is_frozen():
    assert hashlib.sha256(QA.read_bytes()).hexdigest() == FROZEN_SHA256


def test_same_100_tickets_as_the_triage_test_split():
    triage = {json.loads(line)["id"]: json.loads(line)
              for line in (EVAL / "triage_test.jsonl").read_text(encoding="utf-8").splitlines()}
    qa = rows()
    assert len(qa) == 100 and len({r["id"] for r in qa}) == 100
    for r in qa:
        t = triage[r["source"]]
        assert r["text"] == t["text"] and r["triage"] == t["expected"] and r["lang"] == t["lang"], r["id"]


def test_fields_and_values():
    ids = kb_ids()
    for r in rows():
        assert set(r) == FIELDS, r["id"]
        assert r["outcome"] in ("answer", "handoff") and r["why"].strip(), r["id"]
        assert set(r["also_ok"]) <= {"answer", "handoff"} - {r["outcome"]}, r["id"]
        assert set(r["reasons"]) <= REASONS, r["id"]
        assert set(r["articles"]) <= ids, r["id"]
        for pattern in r["facts"]:
            re.compile(pattern)
        if r["outcome"] == "answer":
            assert r["articles"] and not r["reasons"], r["id"]
        else:
            assert r["reasons"] and not r["facts"], r["id"]


def test_policy_hand_offs_follow_the_rules():
    """A ticket that a policy rule hands off (from its triage labels or its text) expects exactly that reason."""
    for r in rows():
        if asks_for_human(r["text"]):
            rule = "human_requested"
        elif reports_compromise(r["text"]):
            rule = "security_or_legal"
        else:
            v = triage_verdict(Triage(**r["triage"]))
            rule = v.reason if v else None
        if rule:
            assert r["outcome"] == "handoff" and r["reasons"] == [rule], r["id"]
        else:
            assert len(r["reasons"]) != 1, r["id"]  # retrieval or answer step decides: several reasons are fine


def test_both_outcomes_and_languages_are_well_represented():
    qa = rows()
    answers = [r for r in qa if r["outcome"] == "answer"]
    assert 30 <= len(answers) <= 50
    for outcome in ("answer", "handoff"):
        langs = [r["lang"] for r in qa if r["outcome"] == outcome]
        assert 0.3 <= langs.count("pt") / len(langs) <= 0.7, outcome
