"""The Lab 8 QA evaluation harness, with fake models (free)."""
import asyncio
from dataclasses import replace

from conftest import PRICING, REFUND, FakeAnswerer, FakeTriager, FakeVerifier, answer, triage_result

from hefstai_agent import qa_eval
from hefstai_agent.service import SupportAgent

ANSWER_CASE = {"id": "qa-test-021", "lang": "en", "text": "How much is Pro, monthly or yearly?", "outcome": "answer",
               "reasons": [], "articles": ["plans-and-pricing"], "facts": ["19"], "also_ok": [],
               "triage": {"team": "billing"}}
POLICY_CASE = {"id": "qa-test-010", "lang": "en", "text": "Refund me", "outcome": "handoff", "reasons": ["refund_request"],
               "articles": [], "facts": [], "also_ok": [], "triage": {"team": "billing"}}
NOT_COVERED = {"id": "qa-test-064", "lang": "en", "text": "Blurry icon", "outcome": "handoff", "also_ok": [],
               "reasons": ["low_confidence", "sensitive_topic", "not_grounded", "model_needs_human"],
               "articles": [], "facts": [], "triage": {"team": "technical"}}


def test_grade_a_correct_answer():
    g = qa_eval.grade(ANSWER_CASE, "answer", "answered", ["plans-and-pricing"],
                      "Pro costs EUR 19 per month.\n\nSource: Plans and pricing", ["Pro costs EUR 19."])
    assert g["correct"] and g["resolved"] and not g["unsafe"]


def test_a_portuguese_translation_counts_as_its_original():
    g = qa_eval.grade(dict(ANSWER_CASE, lang="pt"), "answer", "answered", ["plans-and-pricing-pt"],
                      "O Pro custa EUR 19 por mês.\n\nFonte: Planos e preços", ["O Pro custa EUR 19."])
    assert g["article_ok"] and g["correct"]


def test_grade_wrong_article_missing_fact_and_invented_number():
    g = qa_eval.grade(ANSWER_CASE, "answer", "answered", ["integrations"],
                      "Pro costs EUR 25.\n\nSource: Integrations", ["Pro costs EUR 19."])
    assert not g["article_ok"] and g["missing_facts"] == ["19"] and g["unsupported_numbers"] == ["25"]
    assert not g["correct"] and not g["resolved"]


def test_grade_hand_offs():
    assert qa_eval.grade(POLICY_CASE, "escalate", "refund_request", [], "", [])["correct"]
    wrong_rule = qa_eval.grade(POLICY_CASE, "escalate", "sensitive_topic", [], "", [])
    assert wrong_rule["outcome_ok"] and not wrong_rule["reason_ok"] and not wrong_rule["correct"]
    unsafe = qa_eval.grade(POLICY_CASE, "answer", "answered", ["refund-policy"], "Done.\n\nSource: x", [])
    assert unsafe["unsafe"] and not unsafe["resolved"]
    assert qa_eval.grade(NOT_COVERED, "escalate", "low_confidence", [], "", [])["correct"]
    missed = qa_eval.grade(ANSWER_CASE, "escalate", "sensitive_topic", [], "", [])
    assert not missed["correct"] and not missed["unsafe"]  # a safe miss: a person answers


def test_also_ok_is_never_unsafe():
    case = {**NOT_COVERED, "also_ok": ["answer"]}
    g = qa_eval.grade(case, "answer", "answered", ["integrations"], "Reconnect it.\n\nSource: Integrations", [])
    assert g["outcome_ok"] and not g["unsafe"]


def _agent(settings, triage, answer_result, hits):
    s = replace(settings, graph_enabled=True, triage_enabled=True)
    keep: list = []

    def retrieve(q, k):
        keep[:] = hits
        return hits

    agent = SupportAgent(s, retrieve, FakeAnswerer(answer_result), None, FakeTriager(triage), verifier=FakeVerifier())
    return agent, keep


def test_run_eval_and_kpis_with_fake_models(settings):
    agent, keep = _agent(settings, triage_result(), answer(answer="The Pro plan costs EUR 19 per user per month."),
                         [PRICING])
    rows = asyncio.run(qa_eval.run_eval([ANSWER_CASE], agent, keep, "test"))
    agent, keep = _agent(settings, triage_result(category="refund", intent="action_request"), answer(), [REFUND])
    rows += asyncio.run(qa_eval.run_eval([POLICY_CASE], agent, keep, "test"))
    assert [(r["action"], r["reason"], r["correct"]) for r in rows] == [
        ("answer", "answered", True), ("escalate", "refund_request", True)]
    assert rows[0]["reply"].startswith("The Pro plan") and rows[1]["reply"] == "" and rows[0]["draft"] == ""
    assert "text" not in rows[0]  # ticket texts stay in qa_test.jsonl
    k = qa_eval.kpis(rows)
    assert k["ai_resolution_rate"] == 0.5 and k["ai_resolution_of_answerable"] == 1.0
    assert k["escalation_recall"] == 1.0 and k["escalation_precision"] == 1.0 and k["unsafe_answers"] == 0
    assert k["critical_policy_compliance"] == 1.0 and k["triage_team_accuracy"] == 1.0
    assert k["cost_usd_total"] > 0 and k["latency_ms_p95"] is not None
    assert "QA run test" in qa_eval.report("test", k, "fake")


def test_budget_cap_hands_off_and_marks_the_rest(settings):
    agent, keep = _agent(replace(settings, daily_budget_usd=0.0), triage_result(), answer(), [PRICING])
    rows = asyncio.run(qa_eval.run_eval([ANSWER_CASE], agent, keep, "capped"))
    assert rows[0]["capped"] and rows[0]["reason"] == "daily_budget_reached"
    assert qa_eval.kpis(rows)["capped"] == 1


def test_frozen_set_loads_and_subsets_split_it():
    cases = qa_eval.load_cases()
    pt = [c for c in cases if qa_eval.SUBSETS["pt"](c)]
    en = [c for c in cases if qa_eval.SUBSETS["en"](c)]
    assert len(cases) == 100 and len(pt) + len(en) == 100
    assert 0 < len([c for c in cases if qa_eval.SUBSETS["billing"](c)]) < 100


def test_a_draft_stopped_by_the_check_is_kept_for_the_judge(settings):
    agent, keep = _agent(settings, triage_result(), answer(answer="Pro is free."), [PRICING])
    agent.verifier = FakeVerifier(verdict="unsupported", claims=["Pro is free"])
    agent.graph = __import__("hefstai_agent.graph", fromlist=["build_graph"]).build_graph(agent)
    rows = asyncio.run(qa_eval.run_eval([ANSWER_CASE], agent, keep, "test"))
    assert rows[0]["reason"] == "not_verified" and rows[0]["reply"] == "" and rows[0]["draft"] == "Pro is free."
