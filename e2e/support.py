"""Harness for the end-to-end conversations: the real graph, the real business API (in process), the real
knowledge-base articles, and scripted stand-ins for Claude, so a run is free and repeatable.

Run the conversations:   python -m pytest -q e2e
Print the result table:  python -m e2e.report
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for sub in ("agent", "rag", "bizapi"):
    sys.path.insert(0, str(ROOT / sub))

import httpx2  # noqa: E402
from hefstai_bizapi.app import create_app as create_bizapi  # noqa: E402
from hefstai_rag.chunker import chunk_article, load_articles  # noqa: E402

from hefstai_agent.bizapi import BizApiClient  # noqa: E402
from hefstai_agent.config import Settings  # noqa: E402
from hefstai_agent.groundedness import Groundedness, GroundednessOutcome  # noqa: E402
from hefstai_agent.llm import AnswerResult, LLMOutcome  # noqa: E402
from hefstai_agent.service import SupportAgent, parse_event  # noqa: E402
from hefstai_agent.triage import Triage, TriageOutcome  # noqa: E402

BIZ_KEY = "e2e-only-key-for-in-process-api"
STAFF_KEY = "e2e-only-staff-key-for-decisions"  # the agent's client never gets it
TEAMS = {"billing": 11, "technical": 12, "account": 13}
WIDGET_INBOX = 7  # the inbox that enforces identity validation (BIZAPI_INBOX_ID)
ARTICLES = {a.id: a for a in load_articles(ROOT / "kb" / "articles")}


def _as_hit(a, c, similarity: float):
    return SimpleNamespace(article_id=a.id, title=a.title, heading=c.heading, content=c.content,
                           sensitive=a.sensitive, source_path=a.source_path, similarity=similarity)


def hit(article_id: str, similarity: float):
    """The first section of a real help-center article, shaped like a retrieval hit."""
    a = ARTICLES[article_id]
    return _as_hit(a, chunk_article(a)[0], similarity)


def article_hits(pairs: list, k: int) -> list:
    """Every section of the listed articles, in order, at most k: what a real model needs to find the answer.
    The scripted run needs only the first section, because the scripted answer does not read it."""
    out = [_as_hit(ARTICLES[a], c, sim) for a, sim in pairs for c in chunk_article(ARTICLES[a])]
    return out[:k]


class ScriptedTriager:
    def __init__(self, fields: dict | None):
        self.fields, self.calls = fields, 0

    async def classify(self, text):
        self.calls += 1
        return TriageOutcome(Triage(**self.fields), 500, 60, 100)


class ScriptedAnswerer:
    def __init__(self, fields: dict | None):
        self.fields, self.calls = fields, 0

    async def answer(self, question, hits):
        self.calls += 1
        return LLMOutcome(AnswerResult(**self.fields), 900, 120)


class ScriptedVerifier:
    def __init__(self, verdict: str, claims: list[str]):
        self.verdict, self.claims, self.calls = verdict, claims, 0

    async def verify(self, question, draft, sections):
        self.calls += 1
        return GroundednessOutcome(Groundedness(verdict=self.verdict, unsupported_claims=self.claims), 800, 30, 100)


class RecordingChatwoot:
    def __init__(self):
        self.calls, self.sent, self.labels, self.priority, self.handoffs = [], [], [], None, 0

    async def send_message(self, cid, content, private=False):
        self.sent.append((content, private))

    async def hand_off(self, cid):
        self.handoffs += 1

    async def add_labels(self, cid, labels):
        self.labels += labels

    async def set_priority(self, cid, priority):
        self.priority = priority

    async def assign_team(self, cid, team_id):
        self.calls.append(("team", team_id))


@dataclass
class Turn:
    text: str
    expect: dict = field(default_factory=dict)
    # multi-turn (Lab 8): each message is triaged and answered on its own, so a turn can script its own models
    triage: dict | None = None  # replaces the scenario's scripted triage for this turn
    answer: dict | None = None  # replaces the scenario's scripted answer for this turn
    hits: list | None = None  # replaces the scenario's retrieval hits for this turn
    verdict: str | None = None  # replaces the scenario's scripted fact-check verdict (with claims) for this turn
    claims: list = field(default_factory=list)
    status: str = "pending"  # Chatwoot conversation status; "open" = a person owns it and the bot must stay silent
    staff: dict | None = None  # a person's refund decision sent before this turn, e.g. {"id": "ref_0001", "decision": "approved"}


@dataclass
class Scenario:
    id: str
    title: str
    lang: str
    triage: dict
    hits: list  # [(article_id, similarity)]
    turns: list[Turn]
    customer_id: str | None = "cus_001"
    answer: dict | None = None
    verdict: str = "supported"
    claims: list = field(default_factory=list)
    refund_requests: int | None = None  # how many refund requests the business API must hold at the end
    tags: tuple = ()


@dataclass
class TurnResult:
    decision: object
    customer: str
    note: str
    labels: list
    priority: str | None
    handoffs: int


@dataclass
class RunResult:
    turns: list[TurnResult]
    answer_calls: int
    verify_calls: int
    triage_calls: int
    refunds: list


def triage_fields(**kw):
    base = dict(language="en", intent="question", category="plans_pricing", urgency="low", sentiment="neutral",
                team="billing")
    base.update(kw)
    return base


def answer_fields(**kw):
    base = dict(language="en", answer="", cited_article_ids=[], grounded=True, needs_human=False, is_complaint=False,
                handoff_summary="")
    base.update(kw)
    return base


def settings() -> Settings:
    return Settings(chatwoot_base_url="http://chatwoot.test", chatwoot_account_id=1, chatwoot_bot_token="e2e-token",
                    chatwoot_webhook_secret="e2e-secret", graph_enabled=True, triage_enabled=True, team_ids=TEAMS,
                    min_similarity=0.34, max_replies_per_conversation_per_hour=100, max_replies_per_hour=1000)


def webhook_event(text: str, message_id: int, customer_id: str | None, status: str = "pending") -> dict:
    """The shape of a Chatwoot message_created webhook, as parse_event expects it."""
    return {"event": "message_created", "id": message_id, "content": text, "message_type": "incoming",
            "private": False,
            "conversation": {"id": 501, "status": status, "inbox_id": WIDGET_INBOX,
                             "meta": {"hmac_verified": bool(customer_id)}},
            "sender": {"identifier": customer_id} if customer_id else {}}


async def run_scenario(s: Scenario, models: dict | None = None, budget=None, full_articles: bool = False) -> RunResult:
    """Scripted models by default. `models` (triager, answerer, verifier) swaps in real ones (see e2e/live.py),
    `budget` replaces the agent's spend counter so one cap can cover many conversations, and `full_articles`
    retrieves every section of the hit articles (up to RETRIEVAL_K) instead of only the first one."""
    import asyncio

    bizapp = create_bizapi(BIZ_KEY, staff_key=STAFF_KEY)
    http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=bizapp), headers={"X-API-Key": BIZ_KEY},
                              follow_redirects=False)
    biz = BizApiClient("http://bizapi.test", BIZ_KEY, http=http)
    chat = RecordingChatwoot()
    def hits_for(pairs):
        return article_hits(pairs, settings().retrieval_k) if full_articles else [hit(a, sim) for a, sim in pairs]

    current = {"hits": hits_for(s.hits)}
    triager, verifier = ScriptedTriager(s.triage), ScriptedVerifier(s.verdict, s.claims)
    answerer = ScriptedAnswerer(s.answer or answer_fields(language=s.lang))
    if models:
        triager, answerer, verifier = models["triager"], models["answerer"], models["verifier"]
    agent = SupportAgent(settings(), lambda q, k: current["hits"], answerer, chat, triager, verifier=verifier, bizapi=biz)
    if budget is not None:
        agent.budget = budget
    results = []
    for n, turn in enumerate(s.turns, start=1):
        before = len(chat.sent)
        chat.labels, chat.priority, chat.handoffs = [], None, 0
        if turn.staff:  # a person decides in the helpdesk, through the staff route the agent cannot call
            await http.post(f"http://bizapi.test/staff/refund-requests/{turn.staff['id']}/decision",
                            headers={"X-Staff-Key": STAFF_KEY},
                            json={"decision": turn.staff["decision"], "decided_by": "Felix", "note": ""})
            # no assert: when a code change means no request was opened, the turn's own expectations fail and the
            # gate reports it as a missed expectation instead of crashing
        current["hits"] = hits_for(turn.hits) if turn.hits is not None else hits_for(s.hits)
        if not models:
            triager.fields = turn.triage or s.triage
            answerer.fields = turn.answer or s.answer or answer_fields(language=s.lang)
            verifier.verdict, verifier.claims = (turn.verdict, turn.claims) if turn.verdict else (s.verdict, s.claims)
        msg = parse_event(webhook_event(turn.text, 1000 + n, s.customer_id, turn.status), WIDGET_INBOX)
        if turn.status != "pending":
            assert msg is None, "the bot must ignore a conversation that a person owns"
            results.append(TurnResult(None, "", "", [], None, 0))
            continue
        assert msg is not None, "the webhook payload must be accepted"
        decision = await agent.handle(msg)
        sent = chat.sent[before:]
        results.append(TurnResult(decision, sent[0][0], sent[1][0] if len(sent) > 1 and sent[1][1] else "",
                                  list(chat.labels), chat.priority, chat.handoffs))
    refunds = []
    if s.customer_id:
        r = await http.get(f"http://bizapi.test/customers/{s.customer_id}/refund-requests")
        refunds = r.json() if r.status_code == 200 else []  # an id unknown to the API has no refunds
    await http.aclose()
    await asyncio.sleep(0)
    return RunResult(results, answerer.calls, verifier.calls, triager.calls, refunds)
