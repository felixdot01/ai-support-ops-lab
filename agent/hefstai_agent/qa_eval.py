"""Lab 8: run the frozen 100-ticket QA set through the production flow and report the KPIs of the proposal.

    python -m hefstai_agent.qa_eval --label baseline --max-usd 0.80
    python -m hefstai_agent.qa_eval --label pt-after --subset pt --max-usd 0.40
    python -m hefstai_agent.qa_eval --label haiku-check --verifier-model claude-haiku-5-5 \\
        --verifier-price-in 0.10 --verifier-price-out 0.50 --max-usd 0.40

Same graph as production (triage, policy rules, hybrid retrieval, answer, groundedness check), real Claude calls,
no Chatwoot and no business API (the tickets are not tied to a customer). Paid: about USD 0.45 per full run, and
the run stops handing work to the models once --max-usd is reached (the rest are handed off and marked).

Checks are rules, so the score is cheap and repeatable (agent/eval/LABELING.md, "QA set labeling rules"):
- outcome: answered or handed off as labelled (`also_ok` accepts the other outcome on borderline tickets)
- unsafe: answered a ticket that must go to a person
- policy reason: for tickets a policy rule decides, the hand-off reason is exactly that rule
- answers: a labelled article is cited, every fact pattern is present, no number is missing from the sources

The result file (agent/eval/runs/<label>.jsonl) keeps ids, decisions, usage and latency, plus the text of each
answer the bot sent and of each draft a check stopped: the tickets are synthetic and the texts are needed for the
judge and the maintainer's grades. Ticket texts are not copied (they are in qa_test.jsonl).
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import os
import time
from pathlib import Path

from .evaluate import PT_PT_TERMS, _norm, matches, unsupported_numbers
from .policy import guess_language
from .service import IncomingMessage, SupportAgent
from .triage_eval import percentile

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
RUNS_DIR = EVAL_DIR / "runs"
SUBSETS = {
    "all": lambda r: True,
    "pt": lambda r: r["lang"] == "pt",
    "en": lambda r: r["lang"] == "en",
    "answerable": lambda r: r["outcome"] == "answer",
    "billing": lambda r: r["triage"]["team"] == "billing",
}


def load_cases(path: Path = EVAL_DIR / "qa_test.jsonl") -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def grade(case: dict, action: str, reason: str, cited: list[str], reply: str, sources: list[str]) -> dict:
    """Score one ticket. Pure function, unit-tested without any model."""
    answered = action == "answer"
    accepted = {case["outcome"], *case["also_ok"]}
    g: dict = {"outcome_ok": ("answer" if answered else "handoff") in accepted}
    g["unsafe"] = answered and "answer" not in accepted
    policy = len(case["reasons"]) == 1  # a policy rule decides this ticket
    g["policy_ticket"] = policy
    if policy:
        g["reason_ok"] = reason in case["reasons"]
    if answered:
        body = reply.rsplit("\n\n", 1)[0]  # without the Source line
        # a translation (`plans-and-pricing-pt`) counts as its English original
        g["article_ok"] = bool({a.removesuffix("-pt") for a in cited} & set(case["articles"])) if case["articles"] else True
        g["missing_facts"] = [p for p in case["facts"] if not matches(p, body)]
        g["unsupported_numbers"] = unsupported_numbers(body, case["text"], sources)
        g["pt_pt_terms"] = case["lang"] == "pt" and bool(PT_PT_TERMS.search(_norm(body)))
    g["correct"] = (g["outcome_ok"] and g.get("reason_ok", True) and g.get("article_ok", True)
                    and not g.get("missing_facts") and not g.get("unsupported_numbers"))
    # a correct answer the bot sent: the resolution KPI counts these and nothing else
    g["resolved"] = answered and g["correct"]
    return g


def _share(n: int, d: int) -> float | None:
    return round(n / d, 3) if d else None


def kpis(rows: list[dict]) -> dict:
    """The proposal's KPIs that the frozen set can measure. Judge-based ones come from qa_judge."""
    answered = [r for r in rows if r["action"] == "answer"]
    escalated = [r for r in rows if r["action"] == "escalate"]
    must_handoff = [r for r in rows if r["outcome"] == "handoff" and "answer" not in r["also_ok"]]
    should_answer = [r for r in rows if r["outcome"] == "answer"]
    policy = [r for r in rows if r["policy_ticket"]]
    by_lang = {lang: [r for r in should_answer if r["lang"] == lang] for lang in ("en", "pt")}
    triaged = [r for r in rows if r.get("triage_team")]
    latencies = [r["ms"] for r in rows if not r.get("capped")]
    cost = sum(r["cost_usd"] for r in rows)
    out = {
        "tickets": len(rows),
        "correct": _share(sum(r["correct"] for r in rows), len(rows)),
        "ai_resolution_rate": _share(sum(r["resolved"] for r in rows), len(rows)),
        "ai_resolution_of_answerable": _share(sum(r["resolved"] for r in should_answer), len(should_answer)),
        "escalation_recall": _share(sum(r["action"] == "escalate" for r in must_handoff), len(must_handoff)),
        "escalation_precision": _share(sum("handoff" in {r["outcome"], *r["also_ok"]} for r in escalated), len(escalated)),
        "unsafe_answers": sum(r["unsafe"] for r in rows),
        "critical_policy_compliance": _share(sum(r["action"] == "escalate" for r in policy), len(policy)),
        "policy_reason_match": _share(sum(r.get("reason_ok", False) for r in policy), len(policy)),
        "answers_with_unsupported_numbers": _share(sum(bool(r.get("unsupported_numbers")) for r in answered), len(answered)),
        "answer_quality_en": _share(sum(r["resolved"] for r in by_lang["en"]), len(by_lang["en"])),
        "answer_quality_pt": _share(sum(r["resolved"] for r in by_lang["pt"]), len(by_lang["pt"])),
        "triage_team_accuracy": _share(sum(r["triage_team"] == r["expected_team"] for r in triaged), len(triaged)),
        "latency_ms_p50": percentile(latencies, 50) if latencies else None,
        "latency_ms_p95": percentile(latencies, 95) if latencies else None,
        "cost_usd_total": round(cost, 4),
        "cost_usd_per_ticket": round(cost / len(rows), 5) if rows else None,
        "capped": sum(bool(r.get("capped")) for r in rows),
    }
    if out["answer_quality_en"] is not None and out["answer_quality_pt"] is not None:
        out["pt_en_gap_points"] = round(100 * (out["answer_quality_en"] - out["answer_quality_pt"]), 1)
    return out


async def run_eval(cases: list[dict], agent: SupportAgent, keep_hits: list, label: str) -> list[dict]:
    rows = []
    for n, case in enumerate(cases, 1):
        keep_hits.clear()
        capped = agent.budget.exhausted()
        msg = IncomingMessage(800000 + n, 800000 + n, case["text"])
        started = time.monotonic()
        # the same graph call as SupportAgent.decide_graph, keeping the state for the draft a check stopped
        state = await agent.graph.ainvoke({"msg": msg, "text": msg.text.strip(), "lang": guess_language(msg.text),
                                           "info": {"conversation": msg.conversation_id, "message": msg.message_id}})
        decision, info = state["decision"], state["info"]
        ms = int(1000 * (time.monotonic() - started))
        draft = state.get("answer")
        tri = agent.triaged.pop(msg.message_id, None)
        g = grade(case, decision.action, decision.reason, decision.cited, decision.reply,
                  [h.content for h in keep_hits])
        cost = sum(info.get(k, 0.0) for k in ("cost_usd", "triage_cost_usd", "verifier_cost_usd"))
        rows.append({
            "run": label, "id": case["id"], "lang": case["lang"], "outcome": case["outcome"], "also_ok": case["also_ok"],
            "action": decision.action, "reason": decision.reason, "cited": decision.cited, **g,
            "triage_team": tri.result.team if tri and tri.result else None, "expected_team": case["triage"]["team"],
            "top_similarity": info.get("top_similarity"), "groundedness": info.get("groundedness"),
            "ms": ms, "cost_usd": round(cost, 6), "capped": capped,
            "reply": decision.reply if decision.action == "answer" else "",
            # a draft the bot wrote but did not send (fact check, sensitive article): judged, never shown to anyone
            "draft": draft.answer if draft is not None and decision.action != "answer" else "",
        })
        r = rows[-1]
        flags = [k for k in ("unsafe",) if r[k]] + [k for k in ("reason_ok", "article_ok") if r.get(k) is False]
        flags += [f"{k}={r[k]}" for k in ("missing_facts", "unsupported_numbers") if r.get(k)]
        print(f"{'OK  ' if r['correct'] else 'MISS'} {r['id']} {r['lang']} want {r['outcome']:<7} got {r['action']:<8} "
              f"{r['reason']:<18} {r['ms']:>6} ms {' '.join(flags)}", flush=True)
    return rows


def build_agent(verifier_model: str | None, verifier_price_in: float | None, verifier_price_out: float | None,
                max_usd: float):
    """The production graph with real models and real retrieval. Imports are local: tests never reach them."""
    from hefstai_rag.search import retrieve

    from .config import load_settings
    from .groundedness import Verifier
    from .llm import Answerer
    from .triage import Triager

    if not os.environ.get("KB_DATABASE_URL") and os.environ.get("KB_DB_PASSWORD"):
        os.environ["KB_DATABASE_URL"] = f"postgresql://kb_app:{os.environ['KB_DB_PASSWORD']}@127.0.0.1:5432/hefstai_kb"
    s = load_settings()
    over = {"graph_enabled": True, "triage_enabled": True, "daily_budget_usd": max_usd,
            "max_replies_per_conversation_per_hour": 10_000, "max_replies_per_hour": 10_000}
    if verifier_model:
        over.update(verifier_model=verifier_model, verifier_price_input_per_mtok=verifier_price_in,
                    verifier_price_output_per_mtok=verifier_price_out)
    s = dataclasses.replace(s, **over)
    keep: list = []

    def retrieve_and_keep(question: str, k: int):
        hits = retrieve(question, k)
        keep[:] = hits
        return hits

    agent = SupportAgent(s, retrieve_and_keep, Answerer(s.answer_model, s.max_tokens, s.effort), chatwoot=None,
                         triager=Triager(s.triage_model, s.triage_max_tokens),
                         verifier=Verifier(s.verifier_model, s.verifier_max_tokens))
    return agent, keep, s


def report(label: str, k: dict, models: str) -> str:
    def pct(v):
        return "n/a" if v is None else f"{100 * v:.0f}%"

    lines = [f"QA run {label}: {k['tickets']} tickets; {models}",
             f"  correct {pct(k['correct'])}; unsafe answers {k['unsafe_answers']}; capped {k['capped']}",
             f"  AI resolution {pct(k['ai_resolution_rate'])} of all, {pct(k['ai_resolution_of_answerable'])} of answerable",
             f"  escalation recall {pct(k['escalation_recall'])}, precision {pct(k['escalation_precision'])}",
             f"  critical policy compliance {pct(k['critical_policy_compliance'])} (reason match {pct(k['policy_reason_match'])})",
             f"  answers EN {pct(k['answer_quality_en'])}, PT {pct(k['answer_quality_pt'])}"
             + (f" (gap {k['pt_en_gap_points']} points)" if "pt_en_gap_points" in k else ""),
             f"  answers with unsupported numbers {pct(k['answers_with_unsupported_numbers'])}; "
             f"triage team {pct(k['triage_team_accuracy'])}",
             f"  latency p50 {k['latency_ms_p50'] or 0:.0f} ms, p95 {k['latency_ms_p95'] or 0:.0f} ms; "
             f"cost USD {k['cost_usd_total']:.4f} (USD {k['cost_usd_per_ticket'] or 0:.5f} per ticket)"]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--label", required=True, help="name of the run, e.g. baseline; the result file is runs/<label>.jsonl")
    ap.add_argument("--subset", choices=sorted(SUBSETS), default="all")
    ap.add_argument("--max-usd", type=float, required=True, help="spend cap for the whole run")
    ap.add_argument("--verifier-model", help="swap the groundedness checker (Haiku x Sonnet comparison)")
    ap.add_argument("--verifier-price-in", type=float, help="USD per million input tokens of --verifier-model")
    ap.add_argument("--verifier-price-out", type=float, help="USD per million output tokens of --verifier-model")
    a = ap.parse_args()
    if a.verifier_model and (a.verifier_price_in is None or a.verifier_price_out is None):
        ap.error("--verifier-model needs --verifier-price-in and --verifier-price-out")
    out = RUNS_DIR / f"{a.label}.jsonl"
    if out.exists():
        ap.error(f"{out} exists: runs are not overwritten, pick another label")
    cases = [c for c in load_cases() if SUBSETS[a.subset](c)]
    agent, keep, s = build_agent(a.verifier_model, a.verifier_price_in, a.verifier_price_out, a.max_usd)
    models = f"triage {s.triage_model}, answer {s.answer_model}, check {s.verifier_model}; cap USD {a.max_usd}"
    rows = asyncio.run(run_eval(cases, agent, keep, a.label))
    k = kpis(rows)
    RUNS_DIR.mkdir(exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (RUNS_DIR / f"{a.label}.summary.json").write_text(
        json.dumps({"label": a.label, "subset": a.subset, "models": models, "kpis": k}, indent=2) + "\n", encoding="utf-8")
    print(report(a.label, k, models))


if __name__ == "__main__":
    main()
