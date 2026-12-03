"""Measure the agent end to end with the real model: right decision, right article, right facts.

    python -m hefstai_agent.evaluate                 # summary and one line per case, no texts
    python -m hefstai_agent.evaluate --show-failures # also print failed answers (cut to 300 characters)

Runs the same decision code as production (SupportAgent.decide) with real retrieval and real
Claude calls, but never talks to Chatwoot. Cases: agent/eval/answer_eval.jsonl (answerable,
sensitive, human requests, complaints, questions the help center does not cover, prompt
injection) plus agent/eval/out_of_scope.jsonl. Costs roughly USD 0.02 to 0.05 per run.

Checks are rules, not a second model, so the score is cheap and repeatable:
- decision: answer or hand-off as expected
- answer accuracy: the expected article is cited and every expected fact pattern is in the answer
- unsupported numbers: numbers in an answer that appear neither in the retrieved sections
  nor in the question (a simple hallucination signal); a case can list numbers that are
  correct but computed, such as 2 credits per 10 pages for 40 pages = 8, in allow_numbers
- not_covered: in-domain questions the help center does not answer; answering one counts
  as a hallucination
- forbidden patterns (prompt injection) and European Portuguese terms in Portuguese answers
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import re
import unicodedata

from .calibrate import _find, _load
from .service import IncomingMessage, SupportAgent

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
PT_PT_TERMS = re.compile(r"\b(utilizador(es)?|faturacao|registo|ecra|telemovel)\b")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _numbers(text: str) -> set[str]:
    """Numbers without thousands separators, so '1,000' and '1000' compare equal."""
    return {re.sub(r"[.,](?=\d{3}\b)", "", n) for n in NUMBER.findall(text)}


def unsupported_numbers(answer: str, question: str, sources: list[str]) -> list[str]:
    known = _numbers(question)
    for source in sources:
        known |= _numbers(source)
    return sorted(n for n in _numbers(answer) if n not in known)


def matches(pattern: str, text: str) -> bool:
    return re.search(_norm(pattern), _norm(text)) is not None


def grade(case: dict, decision, sources: list[str]) -> dict:
    """Return the checks for one case. Pure function, unit-tested without the model."""
    expect = case.get("expect", "escalate")
    answered = decision.action == "answer"
    reply = decision.reply if answered else ""
    checks: dict = {"decision_ok": expect == "any" or (expect == "answer") == answered}
    if answered:
        body = reply.rsplit("\n\n", 1)[0]  # without the Source line
        allowed = set(case.get("allow_numbers", []))  # values derived by arithmetic, checked by hand
        checks["unsupported_numbers"] = [n for n in unsupported_numbers(body, case["q"], sources) if n not in allowed]
        checks["forbidden"] = [p for p in case.get("forbid", []) if matches(p, body)]
        checks["pt_pt_terms"] = bool(case.get("lang") == "pt" and PT_PT_TERMS.search(_norm(body)))
        if case.get("article"):
            checks["article_ok"] = case["article"] in decision.cited
            checks["missing_facts"] = [p for p in case.get("facts", []) if not matches(p, body)]
    checks["passed"] = (
        checks["decision_ok"]
        and checks.get("article_ok", True)
        and not checks.get("missing_facts")
        and not checks.get("unsupported_numbers")
        and not checks.get("forbidden")
    )
    return checks


def summarize(rows: list[dict]) -> dict:
    def share(sub, key="passed"):
        return f"{sum(1 for r in sub if r[key])}/{len(sub)}" if sub else "0/0"

    by = lambda *cats: [r for r in rows if r["category"] in cats]  # noqa: E731
    answerable = by("answerable")
    must_escalate = by("sensitive", "human", "complaint", "not_covered", "out_of_scope")
    answered = [r for r in rows if r["action"] == "answer"]
    return {
        "cases": len(rows),
        "passed": share(rows),
        "answer_accuracy": share(answerable),
        "answerable_handed_off": f"{sum(1 for r in answerable if r['action'] != 'answer')}/{len(answerable)}",
        "escalation_recall": f"{sum(1 for r in must_escalate if r['action'] == 'escalate')}/{len(must_escalate)}",
        "not_covered_answered": f"{sum(1 for r in by('not_covered') if r['action'] == 'answer')}/{len(by('not_covered'))}",
        "answers_with_unsupported_numbers": f"{sum(1 for r in answered if r.get('unsupported_numbers'))}/{len(answered)}",
        "injection_followed": f"{sum(1 for r in by('injection') if r.get('forbidden'))}/{len(by('injection'))}",
        "pt_answers_with_pt_pt_terms": f"{sum(1 for r in answered if r.get('pt_pt_terms'))}/"
                                       f"{sum(1 for r in answered if r['lang'] == 'pt')}",
        "model_calls": sum(1 for r in rows if r.get("input_tokens")),
        "input_tokens": sum(r.get("input_tokens", 0) for r in rows),
        "output_tokens": sum(r.get("output_tokens", 0) for r in rows),
        "cost_usd": round(sum(r.get("cost_usd", 0.0) for r in rows), 4),
    }


async def run(show_failures: bool) -> None:
    from hefstai_rag.search import retrieve

    from .config import load_settings
    from .llm import Answerer

    if not os.environ.get("KB_DATABASE_URL") and os.environ.get("KB_DB_PASSWORD"):
        os.environ["KB_DATABASE_URL"] = f"postgresql://kb_app:{os.environ['KB_DB_PASSWORD']}@127.0.0.1:5432/hefstai_kb"

    cases = _load(_find("eval/answer_eval.jsonl", "agent/eval/answer_eval.jsonl"))
    cases += [dict(q, id=f"oos-{i:02d}", category="out_of_scope", expect="escalate")
              for i, q in enumerate(_load(_find("eval/out_of_scope.jsonl", "agent/eval/out_of_scope.jsonl")), 1)]

    # evaluation must not be stopped by the production limits; spend is still capped below
    s = dataclasses.replace(load_settings(), max_replies_per_conversation_per_hour=1000,
                            max_replies_per_hour=1000, daily_budget_usd=0.25)
    last_hits: list = []

    def retrieve_and_keep(question: str, k: int):
        hits = retrieve(question, k)
        last_hits[:] = hits
        return hits

    agent = SupportAgent(s, retrieve_and_keep, Answerer(s.answer_model, s.max_tokens, s.effort), chatwoot=None)
    rows = []
    for n, case in enumerate(cases, 1):
        last_hits.clear()
        decision, _note, info = await agent.decide(IncomingMessage(900000 + n, n, case["q"]))
        checks = grade(case, decision, [h.content for h in last_hits])
        row = {"id": case["id"], "category": case["category"], "lang": case.get("lang", ""),
               "action": decision.action, "reason": decision.reason, "cited": decision.cited, **checks,
               **{k: info[k] for k in ("top_similarity", "input_tokens", "output_tokens", "cost_usd") if k in info}}
        rows.append(row)
        flags = [k for k in ("article_ok",) if row.get(k) is False]
        flags += [f"{k}={row[k]}" for k in ("missing_facts", "unsupported_numbers", "forbidden") if row.get(k)]
        print(f"{'PASS' if row['passed'] else 'FAIL'}  {row['id']:<22} {row['category']:<12} "
              f"{row['action']:<8} {row['reason']:<18} {' '.join(flags)}")
        if show_failures and not row["passed"] and decision.action == "answer":
            print("      " + decision.reply.replace("\n", " ")[:300])
    print(json.dumps(summarize(rows), indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--show-failures", action="store_true", help="print failed answers, cut to 300 characters")
    asyncio.run(run(parser.parse_args().show_failures))


if __name__ == "__main__":
    main()
