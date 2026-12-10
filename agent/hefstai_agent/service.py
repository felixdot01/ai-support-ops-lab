"""Core flow for one customer message: limits, retrieval, Claude, policy, reply or hand-off."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass

from .config import Settings
from .events import PLANS, NullEventStore, message_event
from .limits import DailyBudget, SlidingWindowLimiter
from .llm import Answerer
from .policy import HANDOFF_MESSAGE, SOURCE_LABEL, Decision, asks_for_human, guess_language, reports_compromise
from .routing import plan_routing
from .tracing import NullTracer
from .triage import TRIAGE_FIELDS

log = logging.getLogger("hefstai_agent")


CUSTOMER_ID = re.compile(r"^cus_[0-9]{1,10}$")


@dataclass
class IncomingMessage:
    conversation_id: int
    message_id: int
    text: str
    customer_id: str | None = None  # business-API id from a verified contact identifier, never from message text


def verified_customer_id(payload: dict, verified_inbox_id: int | None) -> str | None:
    """The business-API customer id of the sender, or None. Fails closed: the contact identifier counts only when
    the conversation is in the widget inbox that enforces identity validation (BIZAPI_INBOX_ID) and Chatwoot marks
    the contact as HMAC-verified there. An identifier typed in the dashboard, or set through another inbox or the
    API, is ignored. The message text is never a source of the id."""
    if verified_inbox_id is None:
        return None
    conversation = payload.get("conversation") or {}
    inbox_id = conversation.get("inbox_id")
    if type(inbox_id) is not int or inbox_id != verified_inbox_id:  # bool is an int subclass; True is not inbox 1
        return None
    if (conversation.get("meta") or {}).get("hmac_verified") is not True:
        return None
    identifier = (payload.get("sender") or {}).get("identifier")
    return identifier if isinstance(identifier, str) and CUSTOMER_ID.fullmatch(identifier) else None


def parse_event(payload: dict, verified_inbox_id: int | None = None) -> IncomingMessage | None:
    """Return the customer message to handle, or None for events the bot ignores."""
    if payload.get("event") != "message_created":
        return None
    if payload.get("message_type") != "incoming" or payload.get("private"):
        return None
    conversation = payload.get("conversation") or {}
    if conversation.get("status") != "pending":
        return None  # a human already owns the conversation
    customer_id = verified_customer_id(payload, verified_inbox_id)
    try:
        return IncomingMessage(int(conversation["id"]), int(payload["id"]), str(payload.get("content") or ""), customer_id)
    except (KeyError, TypeError, ValueError):
        return None


class SupportAgent:
    def __init__(self, settings: Settings, retrieve, answerer: Answerer, chatwoot, triager=None, verifier=None, bizapi=None, tracer=None,
                 events=None):
        self.s = settings
        self.retrieve = retrieve  # sync callable(question, k) -> list[SearchHit]
        self.answerer = answerer
        self.chatwoot = chatwoot
        self.triager = triager  # optional; None disables triage and routing
        self.verifier = verifier  # groundedness check, used by the graph flow only
        self.bizapi = bizapi  # business API client, used by the graph flow only (refund requests)
        self.tracer = tracer or NullTracer()  # Langfuse traces, graph flow only
        self.events = events or NullEventStore()  # Lab 9: one row per handled message, no text
        self.triaged: dict[int, object] = {}  # message id -> TriageOutcome | None, filled by the graph flow
        self.graph = None
        if settings.graph_enabled:
            if verifier is None:
                raise SystemExit("GRAPH_ENABLED needs a groundedness verifier.")
            from .graph import build_graph  # imported here so the linear flow does not need langgraph

            self.graph = build_graph(self)
        self.per_conversation = SlidingWindowLimiter(settings.max_replies_per_conversation_per_hour)
        self.global_limit = SlidingWindowLimiter(settings.max_replies_per_hour)
        self.budget = DailyBudget(settings.daily_budget_usd, settings.price_input_per_mtok, settings.price_output_per_mtok)

    async def decide(self, msg: IncomingMessage) -> tuple[Decision, str, dict]:
        """Return the decision, the private hand-off note and log fields. No side effects on Chatwoot."""
        lang = guess_language(msg.text)
        info: dict = {"conversation": msg.conversation_id, "message": msg.message_id}
        text = msg.text.strip()

        def escalate(reason: str, summary: str = "", titles: list[str] | None = None) -> tuple[Decision, str, dict]:
            note = handoff_note(reason, summary, text, titles or [])
            info["reason"] = reason
            return Decision("escalate", reason, HANDOFF_MESSAGE.get(lang, HANDOFF_MESSAGE["en"])), note, info

        if not text:
            return escalate("no_text")
        if asks_for_human(text):
            return escalate("human_requested")
        if reports_compromise(text):
            return escalate("security_or_legal")
        if not self.per_conversation.allow(str(msg.conversation_id)) or not self.global_limit.allow("all"):
            return escalate("rate_limited")
        if self.budget.exhausted():
            return escalate("daily_budget_reached")

        hits = await asyncio.to_thread(self.retrieve, text[:2000], self.s.retrieval_k)
        titles = [f"{h.title} > {h.heading}" for h in hits[:3]]
        top = hits[0].similarity if hits else 0.0
        info["top_similarity"] = round(top, 3)
        if not hits or top < self.s.min_similarity:
            return escalate("low_confidence", titles=titles)
        if hits[0].sensitive:
            return escalate("sensitive_topic", titles=titles)

        outcome = await self.answerer.answer(text[:2000], hits)
        cost = self.budget.record(outcome.input_tokens, outcome.output_tokens)
        info.update(input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=round(cost, 6))
        r = outcome.result
        if r is None:
            return escalate(f"model_{outcome.error}", titles=titles)
        if r.language in ("en", "pt"):
            lang = r.language
        by_id = {h.article_id: h for h in hits}
        cited = [a for a in dict.fromkeys(r.cited_article_ids) if a in by_id]
        if r.needs_human:
            return escalate("model_needs_human", r.handoff_summary, titles)
        if r.is_complaint:
            return escalate("complaint", r.handoff_summary, titles)
        if not r.grounded or not r.answer.strip() or not cited:
            return escalate("not_grounded", r.handoff_summary, titles)
        if any(by_id[a].sensitive for a in cited):
            return escalate("sensitive_topic", r.handoff_summary, titles)

        sources = ", ".join(dict.fromkeys(by_id[a].title for a in cited))
        reply = f"{r.answer.strip()}\n\n{SOURCE_LABEL.get(lang, 'Source')}: {sources}"
        info["reason"] = "answered"
        info["cited"] = cited
        return Decision("answer", "answered", reply, cited), "", info

    async def decide_graph(self, msg: IncomingMessage) -> tuple[Decision, str, dict]:
        """Same contract as decide(), run through the LangGraph flow (see graph.py)."""
        started = time.monotonic()
        with self.tracer.trace(msg.conversation_id, msg.message_id) as trace:
            state = await self.graph.ainvoke({"msg": msg, "text": msg.text.strip(), "lang": guess_language(msg.text),
                                              "info": {"conversation": msg.conversation_id, "message": msg.message_id}})
            info = state["info"]
            cost = sum(info.get(k, 0.0) for k in ("cost_usd", "triage_cost_usd", "verifier_cost_usd"))
            trace.finish(state["decision"].action, info, cost, int(1000 * (time.monotonic() - started)))
        return state["decision"], state.get("note", ""), info

    async def handle(self, msg: IncomingMessage) -> Decision:
        started = time.monotonic()
        try:
            decision, note, info = await (self.decide_graph(msg) if self.graph else self.decide(msg))
        except Exception as e:  # never leave the customer without a reply: hand off and log the error type only
            self.triaged.pop(msg.message_id, None)
            lang = guess_language(msg.text)
            info = {"conversation": msg.conversation_id, "message": msg.message_id,
                    "reason": "internal_error", "decide_error": type(e).__name__}
            decision = Decision("escalate", "internal_error", HANDOFF_MESSAGE.get(lang, HANDOFF_MESSAGE["en"]))
            note = handoff_note("internal_error", "", msg.text.strip(), [])
        await self.deliver(msg, decision, note, info)
        info.update(action=decision.action, ms=int(1000 * (time.monotonic() - started)))
        log.info(json.dumps(info))  # ids, decision and usage only; no message text
        await asyncio.to_thread(self.events.record, message_event(info, guess_language(msg.text)))  # never raises
        return decision

    async def deliver(self, msg: IncomingMessage, decision: Decision, note: str, info: dict) -> None:
        """Send the reply, the note, the routing and the hand-off. Never raises.

        Each step is isolated, so a failed note or label never stops the hand-off. If the reply itself could not
        be sent (after the client's retries), the conversation goes to people anyway, with a note that says so:
        the fallback for a customer who would otherwise wait for a bot that never answers.
        """
        errors: list[str] = []

        async def attempt(name: str, call) -> bool:
            try:
                await call
                return True
            except Exception as e:  # network or API error: record the type only, never content
                errors.append(f"{name}:{type(e).__name__}")
                return False

        reply_sent = await attempt("reply", self.chatwoot.send_message(msg.conversation_id, decision.reply))
        if not reply_sent:
            info["fallback"] = "reply_failed"
            note = REPLY_FAILED_NOTE + ("\n\n" + note if decision.action == "escalate" else "")
        if decision.action == "escalate" or not reply_sent:
            await attempt("note", self.chatwoot.send_message(msg.conversation_id, note, private=True))
        sla_risk = await self.triage_and_route(msg, decision, info)  # never raises
        if info.get("refund_high_value"):
            await self.flag_high_value_refund(msg.conversation_id, info)
        if decision.action == "escalate" or sla_risk or not reply_sent:
            # an answered conversation at SLA risk also goes to people, who see it labelled and prioritised
            info["sla_handoff"] = decision.action != "escalate" and reply_sent
            await attempt("handoff", self.chatwoot.hand_off(msg.conversation_id))
            if info.get("plan") in PLANS:  # Lab 9: the SLA checker reads the plan from this label
                await attempt("plan_label", self.chatwoot.add_labels(msg.conversation_id, [f"plan-{info['plan']}"]))
        if errors:
            info["chatwoot_error"] = errors[0].split(":", 1)[1]  # same field as before Lab 7: the first error type
            info["chatwoot_errors"] = errors

    async def triage_and_route(self, msg: IncomingMessage, decision: Decision, info: dict) -> bool:
        """Classify the message and apply labels, priority, team and note. Never raises: a failure here
        must not stop the reply or the hand-off. Each Chatwoot action is isolated from the others.
        Returns True when the SLA is at risk, so the caller can hand the conversation to a person."""
        text = msg.text.strip()
        if msg.message_id in self.triaged:
            outcome = self.triaged.pop(msg.message_id)  # the graph flow classified before deciding
        elif (self.triager is None or not text or decision.reason in SKIP_TRIAGE_REASONS
                or self.budget.exhausted()):
            return False
        else:
            outcome = await self.classify(text, info)
        if outcome is None:
            return False
        if outcome.result is None:
            return False  # classify() already logged the error
        t = outcome.result
        info["triage"] = {name: getattr(t, name) for name in TRIAGE_FIELDS}
        plan = plan_routing(t, self.s.team_ids)
        info["sla_risk"] = plan.sla_risk
        actions = [("labels", self.chatwoot.add_labels(msg.conversation_id, plan.labels))]
        if plan.priority:
            actions.append(("priority", self.chatwoot.set_priority(msg.conversation_id, plan.priority)))
        if plan.team_id is not None:
            actions.append(("team", self.chatwoot.assign_team(msg.conversation_id, plan.team_id)))
        actions.append(("note", self.chatwoot.send_message(msg.conversation_id, plan.note, private=True)))
        errors = []
        for name, call in actions:
            try:
                await call
            except Exception as e:
                errors.append(f"{name}:{type(e).__name__}")
        if errors:
            info["routing_errors"] = errors
        return plan.sla_risk


    async def flag_high_value_refund(self, conversation_id: int, info: dict) -> None:
        """A refund above the limit is worked first: high priority and a label. Never raises."""
        for name, call in (("priority", self.chatwoot.set_priority(conversation_id, "high")),
                           ("label", self.chatwoot.add_labels(conversation_id, ["refund-over-50"]))):
            try:
                await call
            except Exception as e:
                info.setdefault("routing_errors", []).append(f"{name}:{type(e).__name__}")

    async def classify(self, text: str, info: dict):
        """Run the triage model with a timeout and record its cost. Returns the outcome, or None on a
        timeout or exception (the error type goes to the log). Never raises."""
        if self.triager is None or self.budget.exhausted():
            return None
        try:
            outcome = await asyncio.wait_for(self.triager.classify(text[:2000]), self.s.triage_timeout_seconds)
        except Exception as e:
            info["triage_error"] = type(e).__name__
            return None
        cost = (outcome.input_tokens * self.s.triage_price_input_per_mtok
                + outcome.output_tokens * self.s.triage_price_output_per_mtok) / 1_000_000
        self.budget.record_usd(cost)
        info.update(triage_ms=outcome.ms, triage_cost_usd=round(cost, 6),
                    triage_input_tokens=outcome.input_tokens, triage_output_tokens=outcome.output_tokens)
        if outcome.result is None:
            info["triage_error"] = outcome.error
        return outcome


REPLY_FAILED_NOTE = ("Bot fallback: the bot's reply could not be delivered, so the customer has not been answered. "
                     "Please reply to the customer.")
SKIP_TRIAGE_REASONS = {"no_text", "rate_limited", "daily_budget_reached"}


def handoff_note(reason: str, summary: str, text: str, titles: list[str]) -> str:
    lines = [f"Bot hand-off. Reason: {reason.replace('_', ' ')}."]
    if summary:
        lines.append(f"Summary: {summary}")
    lines.append(f"Last customer message: {text[:300]}{'...' if len(text) > 300 else ''}")
    if titles:
        lines.append("Closest help-center sections: " + "; ".join(titles))
    return "\n".join(lines)
