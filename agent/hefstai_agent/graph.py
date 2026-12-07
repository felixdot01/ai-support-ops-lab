"""LangGraph version of the support flow. Same decisions and hand-off contract as SupportAgent.decide().

    guard -> triage -> gate -> policy -> retrieve -> answer -> verify -> finalize
       each node can end the run early with an escalation (state["decision"] is set)

Nodes only call the parts SupportAgent already owns (limits, budget, retrieval, Claude calls, triage), so
there is one implementation of each rule. A node that escalates sets the decision; every later node is
skipped. Any exception in a node is caught by SupportAgent.handle(), which hands the conversation off.
"""
from __future__ import annotations

import asyncio
import re
from typing import TypedDict

from langgraph.graph import END, StateGraph

from .escalation import refund_is_high_value, triage_verdict
from .groundedness import GroundednessOutcome
from .policy import HANDOFF_MESSAGE, SOURCE_LABEL, Decision, asks_for_human


INVOICE_ID = re.compile(r"\binv_[0-9]{1,10}\b")
REFUND_TIMEOUT = 5.0


class GraphState(TypedDict, total=False):
    msg: object  # IncomingMessage
    text: str
    lang: str
    info: dict
    human: bool  # the customer asked for a person
    triage: object  # Triage | None
    hits: list
    titles: list
    answer: object  # AnswerResult
    cited: list
    by_id: dict
    decision: Decision
    note: str


def build_graph(agent):
    """Compile the graph for one SupportAgent. Nodes read agent.s, agent.retrieve, agent.answerer, ..."""
    # imported here: service.py imports this module lazily, and handoff_note lives in service.py
    from .service import handoff_note

    def escalate(state: GraphState, reason: str, summary: str = "", titles: list | None = None) -> dict:
        lang = state["lang"]
        state["info"]["reason"] = reason
        return {
            "decision": Decision("escalate", reason, HANDOFF_MESSAGE.get(lang, HANDOFF_MESSAGE["en"])),
            "note": handoff_note(reason, summary, state["text"], titles or state.get("titles") or []),
        }

    def go_on(state: GraphState) -> str:
        return END if state.get("decision") else "next"

    async def guard(state: GraphState) -> dict:
        msg, text = state["msg"], state["text"]
        if not text:
            return escalate(state, "no_text")
        if asks_for_human(text):
            return {"human": True}  # decided after triage so the conversation is still labelled and routed
        if not agent.per_conversation.allow(str(msg.conversation_id)) or not agent.global_limit.allow("all"):
            return escalate(state, "rate_limited")
        if agent.budget.exhausted():
            return escalate(state, "daily_budget_reached")
        return {}

    async def triage(state: GraphState) -> dict:
        if agent.triager is None:
            return {}
        outcome = await agent.classify(state["text"], state["info"])
        agent.triaged[state["msg"].message_id] = outcome  # SupportAgent.triage_and_route applies the routing
        return {"triage": outcome.result if outcome else None}

    async def gate(state: GraphState) -> dict:
        return escalate(state, "human_requested") if state.get("human") else {}

    async def policy(state: GraphState) -> dict:
        """Escalation rules that need only the triage result. They run before retrieval and any answer call."""
        verdict = triage_verdict(state.get("triage"))
        if verdict is None:
            return {}
        if verdict.reason == "refund_request":
            return await refund(state)
        return escalate(state, verdict.reason)

    async def refund(state: GraphState) -> dict:
        """Open a refund request when the customer names an invoice and the contact id is known. The request
        always waits for a person: nothing here approves or issues money. Any failure only changes the note."""
        msg, info = state["msg"], state["info"]
        invoice = INVOICE_ID.search(state["text"])
        if agent.bizapi is None or not msg.customer_id:
            return escalate(state, "refund_request", "Refund asked for; customer account not linked, no request opened.")
        if invoice is None:
            return escalate(state, "refund_request", "Refund asked for; ask the customer for the invoice number.")
        try:
            req = await asyncio.wait_for(
                agent.bizapi.create_refund_request(msg.customer_id, invoice.group(0), state["text"][:300]), REFUND_TIMEOUT)
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            info["refund_error"] = f"api_status_{code}" if code else type(e).__name__
            return escalate(state, "refund_request", f"Refund asked for; request not opened ({info['refund_error']}).")
        amount = float(req["amount_eur"])
        info.update(refund_request=req["id"], refund_amount_eur=amount)
        summary = f"Refund request {req['id']} opened for {req['invoice_id']} (EUR {amount:.2f}), pending your approval."
        if refund_is_high_value(amount):
            info["refund_high_value"] = True
            return escalate(state, "refund_over_limit", summary + " Above EUR 50: review first.")
        return escalate(state, "refund_request", summary)

    async def retrieve(state: GraphState) -> dict:
        hits = await asyncio.to_thread(agent.retrieve, state["text"][:2000], agent.s.retrieval_k)
        titles = [f"{h.title} > {h.heading}" for h in hits[:3]]
        # hybrid search orders by fused rank, so judge confidence by the best cosine similarity in the set
        top = max((h.similarity for h in hits), default=0.0)
        state["info"]["top_similarity"] = round(top, 3)
        out = {"hits": hits, "titles": titles}
        if not hits or top < agent.s.min_similarity:
            return {**out, **escalate(state, "low_confidence", titles=titles)}
        if hits[0].sensitive:
            return {**out, **escalate(state, "sensitive_topic", titles=titles)}
        return out

    async def answer(state: GraphState) -> dict:
        info, hits, titles = state["info"], state["hits"], state["titles"]
        outcome = await agent.answerer.answer(state["text"][:2000], hits)
        cost = agent.budget.record(outcome.input_tokens, outcome.output_tokens)
        info.update(input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=round(cost, 6))
        r = outcome.result
        if r is None:
            return escalate(state, f"model_{outcome.error}", titles=titles)
        lang = r.language if r.language in ("en", "pt") else state["lang"]
        state = {**state, "lang": lang}
        by_id = {h.article_id: h for h in hits}
        cited = [a for a in dict.fromkeys(r.cited_article_ids) if a in by_id]
        keep = {"lang": lang, "answer": r, "cited": cited, "by_id": by_id}
        if r.needs_human:
            return {**keep, **escalate(state, "model_needs_human", r.handoff_summary)}
        if r.is_complaint:
            return {**keep, **escalate(state, "complaint", r.handoff_summary)}
        if not r.grounded or not r.answer.strip() or not cited:
            return {**keep, **escalate(state, "not_grounded", r.handoff_summary)}
        if any(by_id[a].sensitive for a in cited):
            return {**keep, **escalate(state, "sensitive_topic", r.handoff_summary)}
        return keep

    async def verify(state: GraphState) -> dict:
        """Second opinion on the draft. Fails closed: no clean verdict means a person answers."""
        info, r = state["info"], state["answer"]
        sections = [h for h in state["hits"] if h.article_id in state["cited"]]
        try:
            outcome = await asyncio.wait_for(
                agent.verifier.verify(state["text"][:2000], r.answer, sections), agent.s.verifier_timeout_seconds)
        except Exception as e:
            info["verifier_error"] = type(e).__name__
            outcome = GroundednessOutcome(None, 0, 0, 0, type(e).__name__)
        cost = (outcome.input_tokens * agent.s.verifier_price_input_per_mtok
                + outcome.output_tokens * agent.s.verifier_price_output_per_mtok) / 1_000_000
        agent.budget.record_usd(cost)
        info.update(verifier_ms=outcome.ms, verifier_cost_usd=round(cost, 6))
        if outcome.passed:
            info["groundedness"] = "supported"
            return {}
        # the log keeps the verdict and a count; the claims themselves go only to the private note
        info["groundedness"] = outcome.result.verdict if outcome.result else "error"
        if outcome.error:
            info["verifier_error"] = outcome.error
            return escalate(state, "not_verified", r.handoff_summary)
        claims = outcome.result.unsupported_claims
        info["unsupported_claims"] = len(claims)
        summary = (r.handoff_summary + " " if r.handoff_summary else "") + (
            "Draft reply not sent; unsupported claims: " + "; ".join(claims) if claims else "Draft reply not sent.")
        return escalate(state, "not_verified", summary)

    async def finalize(state: GraphState) -> dict:
        r, by_id, cited, lang = state["answer"], state["by_id"], state["cited"], state["lang"]
        sources = ", ".join(dict.fromkeys(by_id[a].title for a in cited))
        reply = f"{r.answer.strip()}\n\n{SOURCE_LABEL.get(lang, 'Source')}: {sources}"
        state["info"].update(reason="answered", cited=cited)
        return {"decision": Decision("answer", "answered", reply, cited), "note": ""}

    g = StateGraph(GraphState)
    for name, fn in (("guard", guard), ("triage", triage), ("gate", gate), ("policy", policy), ("retrieve", retrieve),
                     ("answer", answer), ("verify", verify), ("finalize", finalize)):
        g.add_node(name, fn)
    g.set_entry_point("guard")
    order = ["guard", "triage", "gate", "policy", "retrieve", "answer", "verify", "finalize"]
    for here, there in zip(order, order[1:]):
        if here == "triage":
            g.add_edge("triage", "gate")  # triage never ends the run
        else:
            g.add_conditional_edges(here, go_on, {"next": there, END: END})
    g.add_edge("finalize", END)
    return g.compile()
