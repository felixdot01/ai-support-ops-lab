"""LangGraph version of the support flow. Same decisions and hand-off contract as SupportAgent.decide().

    guard -> triage -> gate -> policy -> account -> retrieve -> answer -> verify -> finalize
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

from .account import account_reply, account_topics, fetch_facts, sign_in_reply
from .assist import build_note, fetch_customer
from .escalation import refund_is_high_value, triage_verdict
from .groundedness import GroundednessOutcome
from .tracing import MODEL_NODES
from .policy import SOURCE_LABEL, Decision, asks_for_human, handoff_reply, reports_compromise


INVOICE_ID = re.compile(r"\binv_[0-9]{1,10}\b")
REFUND_TIMEOUT = 5.0
NO_LOOKUP_REASONS = frozenset({"no_text", "rate_limited", "daily_budget_reached", "account_lookup_failed"})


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
    async def escalate(state: GraphState, reason: str, summary: str = "", titles: list | None = None) -> dict:
        """Decide to hand off and build the private note (agent assist). The customer lookup is skipped for
        the cheap early stops, so an abusive sender cannot trigger business-API calls."""
        lang, msg = state["lang"], state["msg"]
        customer = None
        if agent.bizapi is not None and msg.customer_id and reason not in NO_LOOKUP_REASONS:
            customer = await fetch_customer(agent.bizapi, msg.customer_id)
        plan = ((customer or {}).get("plan") or {}).get("plan")
        if isinstance(plan, str):
            state["info"]["plan"] = plan  # an enum (free, starter, pro, business): SLA label and events
        answer_draft = state.get("answer")
        draft = answer_draft.answer if answer_draft is not None else ""
        by_id = state.get("by_id") or {}
        cited_titles = [f"{by_id[a].title} > {by_id[a].heading}" for a in state.get("cited") or []]
        titles = list(dict.fromkeys(cited_titles + list(titles or state.get("titles") or [])))[:5]
        state["info"]["reason"] = reason
        state["info"]["assist"] = {"customer": customer is not None, "draft": bool(draft.strip())}
        return {
            "decision": Decision("escalate", reason, handoff_reply(lang, reason, state["info"].get("refund_request"))),
            "note": build_note(reason, summary, state["text"], titles, customer, draft,
                               "draft, not sent; not checked, verify before using" if reason != "not_verified"
                               else "draft, not sent; it FAILED the fact check, do not reuse as is"),
        }

    def go_on(state: GraphState) -> str:
        return END if state.get("decision") else "next"

    async def guard(state: GraphState) -> dict:
        msg, text = state["msg"], state["text"]
        if not text:
            return await escalate(state, "no_text")
        if asks_for_human(text):
            return {"human": True}  # decided after triage so the conversation is still labelled and routed
        if not agent.per_conversation.allow(str(msg.conversation_id)) or not agent.global_limit.allow("all"):
            return await escalate(state, "rate_limited")
        if agent.budget.exhausted():
            return await escalate(state, "daily_budget_reached")
        return {}

    async def triage(state: GraphState) -> dict:
        if agent.triager is None:
            return {}
        outcome = await agent.classify(state["text"], state["info"])
        agent.triaged[state["msg"].message_id] = outcome  # SupportAgent.triage_and_route applies the routing
        result = outcome.result if outcome else None
        # the triage model reads the language better than the word-list guess; "other" keeps the guess
        return {"triage": result, **({"lang": result.language} if result and result.language in ("en", "pt") else {})}

    async def gate(state: GraphState) -> dict:
        return await escalate(state, "human_requested") if state.get("human") else {}

    async def policy(state: GraphState) -> dict:
        """Escalation rules that need only the message or the triage result. They run before retrieval and any
        answer call. A reported account compromise is checked on the text, so it holds even without triage."""
        if reports_compromise(state["text"]):
            return await escalate(state, "security_or_legal")
        verdict = triage_verdict(state.get("triage"))
        if verdict is None:
            return {}
        if verdict.reason == "refund_request":
            return await refund(state)
        return await escalate(state, verdict.reason)

    async def refund(state: GraphState) -> dict:
        """Open a refund request when the customer names an invoice and the contact id is known. The request
        always waits for a person: nothing here approves or issues money. Any failure only changes the note."""
        msg, info = state["msg"], state["info"]
        invoice = INVOICE_ID.search(state["text"])
        if agent.bizapi is None or not msg.customer_id:
            return await escalate(state, "refund_request", "Refund asked for; customer account not linked, no request opened.")
        if invoice is None:
            return await escalate(state, "refund_request", "Refund asked for; ask the customer for the invoice number.")
        try:
            req = await asyncio.wait_for(
                agent.bizapi.create_refund_request(msg.customer_id, invoice.group(0), state["text"][:300]), REFUND_TIMEOUT)
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            info["refund_error"] = f"api_status_{code}" if code else type(e).__name__
            summary = f"Refund asked for; request not opened ({info['refund_error']})."
            if code == 409:  # one request per invoice: show the person where the existing one stands
                summary += await existing_refund(msg.customer_id, invoice.group(0), info)
            return await escalate(state, "refund_request", summary)
        amount = float(req["amount_eur"])
        info.update(refund_request=req["id"], refund_amount_eur=amount)
        summary = f"Refund request {req['id']} opened for {req['invoice_id']} (EUR {amount:.2f}), pending your approval."
        if refund_is_high_value(amount):
            info["refund_high_value"] = True
            return await escalate(state, "refund_over_limit", summary + " Above EUR 50: review first.")
        return await escalate(state, "refund_request", summary)

    async def existing_refund(customer_id: str, invoice_id: str, info: dict) -> str:
        """Best effort: the status of the request already open for this invoice, for the private note only."""
        try:
            rows = await asyncio.wait_for(agent.bizapi.refund_requests(customer_id), REFUND_TIMEOUT)
            r = next(r for r in rows if r["invoice_id"] == invoice_id)
        except Exception:
            return ""
        info.update(refund_existing=r["id"], refund_existing_status=r["status"])
        decided = r.get("decision")
        by = f" by {decided['by']} on {decided['at'][:10]}" if decided else ""
        return f" Existing request {r['id']}: {r['status']}{by}."

    async def account(state: GraphState) -> dict:
        """Account status questions (credits, plan, renewal, invoices) get a template reply with the API's values,
        after the policy rules and before any answer call. Off while the business API is not configured, so the
        flow stays as before. A contact that is not verified is asked to sign in; an API failure hands off."""
        if agent.bizapi is None:
            return {}
        topics = account_topics(state["text"])
        if not topics:
            return {}
        msg, info, lang = state["msg"], state["info"], state["lang"]
        info["account_topics"] = topics
        if not msg.customer_id:
            info["reason"] = "account_sign_in"
            return {"decision": Decision("answer", "account_sign_in", sign_in_reply(lang)), "note": ""}
        try:
            facts = await fetch_facts(agent.bizapi, msg.customer_id, topics)
            reply = account_reply(lang, topics, facts)
        except Exception as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            info["account_error"] = f"api_status_{code}" if code else type(e).__name__
            return await escalate(state, "account_lookup_failed",
                                  f"Account question ({', '.join(topics)}); lookup failed ({info['account_error']}).")
        info["reason"] = "account_answered"
        return {"decision": Decision("answer", "account_answered", reply), "note": ""}

    async def retrieve(state: GraphState) -> dict:
        hits = await asyncio.to_thread(agent.retrieve, state["text"][:2000], agent.s.retrieval_k)
        titles = [f"{h.title} > {h.heading}" for h in hits[:3]]
        # hybrid search orders by fused rank, so judge confidence by the best cosine similarity in the set
        top = max((h.similarity for h in hits), default=0.0)
        state["info"]["top_similarity"] = round(top, 3)
        out = {"hits": hits, "titles": titles}
        if not hits or top < agent.s.min_similarity:
            return {**out, **await escalate(state, "low_confidence", titles=titles)}
        if hits[0].sensitive:
            return {**out, **await escalate(state, "sensitive_topic", titles=titles)}
        return out

    async def answer(state: GraphState) -> dict:
        info, hits, titles = state["info"], state["hits"], state["titles"]
        outcome = await agent.answerer.answer(state["text"][:2000], hits)
        cost = agent.budget.record(outcome.input_tokens, outcome.output_tokens)
        info.update(input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=round(cost, 6))
        r = outcome.result
        if r is None:
            return await escalate(state, f"model_{outcome.error}", titles=titles)
        lang = r.language if r.language in ("en", "pt") else state["lang"]
        by_id = {h.article_id: h for h in hits}
        cited = [a for a in dict.fromkeys(r.cited_article_ids) if a in by_id]
        keep = {"lang": lang, "answer": r, "cited": cited, "by_id": by_id}
        state = {**state, **keep}  # so the hand-off note can show the cited articles and the unsent draft
        if r.needs_human:
            return {**keep, **await escalate(state, "model_needs_human", r.handoff_summary)}
        if r.is_complaint:
            return {**keep, **await escalate(state, "complaint", r.handoff_summary)}
        if not r.grounded or not r.answer.strip() or not cited:
            return {**keep, **await escalate(state, "not_grounded", r.handoff_summary)}
        if any(by_id[a].sensitive for a in cited):
            return {**keep, **await escalate(state, "sensitive_topic", r.handoff_summary)}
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
        info.update(verifier_ms=outcome.ms, verifier_cost_usd=round(cost, 6),
                    verifier_input_tokens=outcome.input_tokens, verifier_output_tokens=outcome.output_tokens)
        if outcome.passed:
            info["groundedness"] = "supported"
            return {}
        # the log keeps the verdict and a count; the claims themselves go only to the private note
        info["groundedness"] = outcome.result.verdict if outcome.result else "error"
        if outcome.error:
            info["verifier_error"] = outcome.error
            return await escalate(state, "not_verified", r.handoff_summary)
        claims = outcome.result.unsupported_claims
        info["unsupported_claims"] = len(claims)
        summary = (r.handoff_summary + " " if r.handoff_summary else "") + (
            "Draft reply not sent; unsupported claims: " + "; ".join(claims) if claims else "Draft reply not sent.")
        return await escalate(state, "not_verified", summary)

    async def finalize(state: GraphState) -> dict:
        r, by_id, cited, lang = state["answer"], state["by_id"], state["cited"], state["lang"]
        sources = ", ".join(dict.fromkeys(by_id[a].title for a in cited))
        reply = f"{r.answer.strip()}\n\n{SOURCE_LABEL.get(lang, 'Source')}: {sources}"
        state["info"].update(reason="answered", cited=cited)
        return {"decision": Decision("answer", "answered", reply, cited), "note": ""}

    def traced(name: str, fn):
        """Wrap a node so it shows up in the trace; a node that raises still propagates the error."""
        model = getattr(agent.s, MODEL_NODES[name]) if name in MODEL_NODES else None

        async def wrapped(state: GraphState) -> dict:
            with agent.tracer.node(name, model) as obs:
                out = await fn(state)
                obs.done(name, {**state["info"], **({"reason": out["decision"].reason} if "decision" in out else {})}, model)
                return out

        return wrapped

    g = StateGraph(GraphState)
    for name, fn in (("guard", guard), ("triage", triage), ("gate", gate), ("policy", policy), ("account", account),
                     ("retrieve", retrieve),
                     ("answer", answer), ("verify", verify), ("finalize", finalize)):
        g.add_node(name, traced(name, fn))
    g.set_entry_point("guard")
    order = ["guard", "triage", "gate", "policy", "account", "retrieve", "answer", "verify", "finalize"]
    for here, there in zip(order, order[1:]):
        if here == "triage":
            g.add_edge("triage", "gate")  # triage never ends the run
        else:
            g.add_conditional_edges(here, go_on, {"next": there, END: END})
    g.add_edge("finalize", END)
    return g.compile()
