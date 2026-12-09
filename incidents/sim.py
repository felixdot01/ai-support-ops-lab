"""Local incident simulator (Lab 7). Free: no Anthropic key, no Chatwoot, no database, no network beyond loopback.

    python -m incidents.sim                     # from the repository root; listens on 127.0.0.1:8300
    then open incidents/lab-07.http in VS Code (REST Client) or a JetBrains IDE, or use curl

One process holds three things, all reached over real HTTP on the loopback interface:
- the real support agent (agent/hefstai_agent: webhook, signature check, queue, linear flow, Chatwoot client with
  retries, the Anthropic SDK with its own retries and timeouts);
- fake upstreams: an Anthropic Messages API at /fake/anthropic and the Chatwoot API at /fake/chatwoot, both
  recording every call;
- lab controls at /lab: inject a fault, send a customer message as Chatwoot would (signed), edit an article,
  check and rebuild the index, read what happened.

The knowledge base is a copy of kb/articles in a temporary folder, indexed in memory by keyword overlap. Editing
it never touches the repository. The fake model answers only from the sections it is given, like the real one is
told to, so a stale index produces a stale answer.

Faults (POST /lab/fault):
    {"anthropic": "401"}        model API key wrong or revoked
    {"anthropic": "429"}        model rate limit, every call
    {"anthropic": "429_once"}   one 429, then normal: the SDK's backoff hides it
    {"anthropic": "timeout"}    the model answers after the client timeout
    {"chatwoot": "503_once"}    one Chatwoot 503 on the hand-off: the agent's retries hide it
    {"chatwoot": "down"}        every Chatwoot call fails: the reply cannot be delivered
    {"webhook": "secret_rotated"}  Chatwoot signs with a new secret the agent does not have
    {}                          clear all faults
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import re
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for sub in ("agent", "rag"):
    if str(ROOT / sub) not in sys.path:
        sys.path.insert(0, str(ROOT / sub))

import anthropic  # noqa: E402
import httpx2  # noqa: E402
from fastapi import FastAPI, Request, Response  # noqa: E402
from hefstai_rag.chunker import chunk_article, load_articles  # noqa: E402
from hefstai_rag.ingest import article_hash, index_drift  # noqa: E402

from hefstai_agent.app import create_app  # noqa: E402
from hefstai_agent.chatwoot import ChatwootClient  # noqa: E402
from hefstai_agent.config import Settings  # noqa: E402
from hefstai_agent.llm import Answerer  # noqa: E402
from hefstai_agent.retry import RetryPolicy  # noqa: E402
from hefstai_agent.service import SupportAgent  # noqa: E402

PORT = 8300
# local only: the simulated Chatwoot and the agent share this value; it protects nothing real
AGENT_SECRET = "sim-webhook-secret"  # noqa: S105  # nosec B105
INDEX_TAG = "sim-keyword-index"
WORD = re.compile(r"[a-zà-ú0-9]+")
STOP = set("a an and are can do does for how i is it me my of on or the to what with you your".split())

log = logging.getLogger("hefstai_agent")


@dataclass
class LabState:
    kb_dir: Path
    faults: dict = field(default_factory=dict)
    anthropic_calls: int = 0
    chatwoot_calls: list = field(default_factory=list)   # (call, conversation, private, first 160 characters)
    agent_logs: list = field(default_factory=list)       # the agent's own JSON log lines
    index: list = field(default_factory=list)            # (hit, words)
    indexed: dict = field(default_factory=dict)          # article id -> hash, like kb_articles.content_hash
    next_conversation: int = 1000
    next_message: int = 1

    def reindex(self) -> int:
        articles = load_articles(self.kb_dir)
        self.index = []
        for a in articles:
            for c in chunk_article(a):
                hit = SimpleNamespace(article_id=a.id, title=a.title, heading=c.heading, content=c.content,
                                      sensitive=a.sensitive, source_path=a.source_path, similarity=0.0)
                self.index.append((hit, set(WORD.findall(f"{a.title} {c.heading} {c.content}".lower())) - STOP))
        self.indexed = {a.id: article_hash(a, INDEX_TAG) for a in articles}
        return len(articles)

    def search(self, question: str, k: int) -> list:
        words = set(WORD.findall(question.lower())) - STOP
        scored = []
        for hit, doc in self.index:
            overlap = len(words & doc) / (len(words) or 1)
            scored.append(SimpleNamespace(**{**vars(hit), "similarity": round(overlap, 3)}))
        scored.sort(key=lambda h: h.similarity, reverse=True)
        return scored[:k]


class _Capture(logging.Handler):
    def __init__(self, state: LabState):
        super().__init__()
        self.state = state

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.state.agent_logs.append(json.loads(record.getMessage()))
        except ValueError:
            pass


# --- fake Anthropic --------------------------------------------------------------------------------------------

PRICE_ROW = re.compile(r"\|\s*Monthly price per user\s*\|([^|]*)\|([^|]*)\|([^|]*)\|")


def fake_answer(user_content: str) -> dict:
    """Answer from the given sections only, like the real prompt asks. Knows pricing; anything else is handed off."""
    question = user_content.rsplit("<customer_message>", 1)[-1].lower()
    sections = re.findall(r'<section article_id="([^"]+)"[^>]*>(.*?)</section>', user_content, re.S)
    found = [(aid, m) for aid, text in sections if (m := PRICE_ROW.search(text))]
    if found and "pro" in question and any(w in question for w in ("cost", "price", "much")):
        aid, price = found[0]
        answer = f"The Pro plan costs {price.group(3).strip()} per user per month, billed monthly."
        return {"language": "en", "answer": answer, "cited_article_ids": [aid], "grounded": True,
                "needs_human": False, "is_complaint": False, "handoff_summary": "Asks about Pro pricing."}
    return {"language": "en", "answer": "", "cited_article_ids": [], "grounded": False, "needs_human": False,
            "is_complaint": False, "handoff_summary": "Question the simulator does not answer."}


def add_fake_upstreams(app: FastAPI, state: LabState) -> None:
    @app.post("/fake/anthropic/v1/messages")
    async def messages(request: Request) -> Response:
        state.anthropic_calls += 1
        body = await request.json()  # read first: in the timeout case the client is gone before the sleep ends
        fault = state.faults.get("anthropic")
        error = {"type": "error", "error": {"type": "", "message": "simulated"}}
        if fault == "401":
            error["error"]["type"] = "authentication_error"
            return Response(json.dumps(error), 401, media_type="application/json")
        if fault == "429" or (fault == "429_once" and state.faults.pop("anthropic")):
            error["error"]["type"] = "rate_limit_error"
            return Response(json.dumps(error), 429, {"retry-after": "1"}, media_type="application/json")
        if fault == "timeout":
            await asyncio.sleep(10)
        user = body["messages"][0]["content"]
        result = fake_answer(user if isinstance(user, str) else user[0]["text"])
        return Response(json.dumps({
            "id": f"msg_sim_{state.anthropic_calls}", "type": "message", "role": "assistant", "model": body["model"],
            "content": [{"type": "text", "text": json.dumps(result)}], "stop_reason": "end_turn",
            "stop_sequence": None, "usage": {"input_tokens": 900, "output_tokens": 60},
        }), media_type="application/json")

    @app.api_route("/fake/chatwoot/api/v1/accounts/{account}/conversations/{cid}/{call}", methods=["GET", "POST"])
    async def chatwoot(cid: int, call: str, request: Request) -> Response:
        body = await request.json() if request.method == "POST" else {}
        fault = state.faults.get("chatwoot")
        if fault == "down":
            state.chatwoot_calls.append({"call": call, "conversation": cid, "status": 503})
            return Response(status_code=503)
        if fault == "503_once" and call == "toggle_status":
            state.faults.pop("chatwoot")
            state.chatwoot_calls.append({"call": call, "conversation": cid, "status": 503})
            return Response(status_code=503)
        entry = {"call": call, "conversation": cid, "status": 200}
        if call == "messages":
            entry.update(private=body.get("private", False), text=str(body.get("content", ""))[:160])
        state.chatwoot_calls.append(entry)
        return Response(json.dumps({"payload": []}), media_type="application/json")


# --- lab controls ----------------------------------------------------------------------------------------------

def sign(secret: str, body: bytes) -> dict:
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"X-Chatwoot-Timestamp": ts, "X-Chatwoot-Signature": f"sha256={sig}", "Content-Type": "application/json"}


def add_lab_routes(app: FastAPI, state: LabState, base_url: str) -> None:
    @app.post("/lab/fault")
    async def fault(request: Request) -> dict:
        state.faults = dict(await request.json() or {})
        return {"faults": state.faults}

    @app.post("/lab/reset")
    async def reset() -> dict:
        state.faults, state.chatwoot_calls, state.agent_logs, state.anthropic_calls = {}, [], [], 0
        return {"ok": True}

    @app.post("/lab/send")
    async def send(request: Request) -> dict:
        """Deliver a customer message the way Chatwoot does: a signed webhook. If the webhook fails, Chatwoot
        gives up on the bot and opens the conversation for the team (its agent-bot behaviour)."""
        data = await request.json()
        cid, mid = state.next_conversation, state.next_message
        state.next_conversation += 1
        state.next_message += 1
        body = json.dumps({"event": "message_created", "id": mid, "content": data.get("text", ""),
                           "message_type": "incoming", "private": False,
                           "conversation": {"id": cid, "status": "pending"}}).encode()
        secret = "rotated-in-chatwoot" if state.faults.get("webhook") == "secret_rotated" else AGENT_SECRET
        async with httpx2.AsyncClient(timeout=5.0) as http:
            r = await http.post(f"{base_url}/hooks/chatwoot", content=body, headers=sign(secret, body))
        result = {"conversation": cid, "webhook_status": r.status_code}
        if r.status_code >= 400:
            state.chatwoot_calls.append({"call": "chatwoot_opened_after_webhook_failure", "conversation": cid,
                                         "status": r.status_code})
            result["chatwoot"] = "webhook failed; conversation opened for the human team, no bot reply"
        return result

    @app.get("/lab/conversation/{cid}")
    async def conversation(cid: int, wait: float = 15.0) -> dict:
        """What happened to one conversation. Waits up to `wait` seconds for the agent's log line."""
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if any(e.get("conversation") == cid for e in state.agent_logs) or any(
                    c["call"] == "chatwoot_opened_after_webhook_failure" and c["conversation"] == cid
                    for c in state.chatwoot_calls):
                break
            await asyncio.sleep(0.1)
        return {"agent_log": [e for e in state.agent_logs if e.get("conversation") == cid],
                "chatwoot_calls": [c for c in state.chatwoot_calls if c["conversation"] == cid],
                "retries": [e for e in state.agent_logs if "http_retry" in e],
                "anthropic_calls_so_far": state.anthropic_calls}

    @app.post("/lab/kb/edit")
    async def kb_edit(request: Request) -> dict:
        """Change a price in the copy of the plans article, as a team member would in Git."""
        data = await request.json()
        p = state.kb_dir / "02-plans-and-pricing.md"
        text = p.read_text(encoding="utf-8")
        old, new = data.get("old", "EUR 19 |"), data.get("new", "EUR 21 |")
        if old not in text:
            return {"changed": False}
        p.write_text(text.replace(old, new), encoding="utf-8")
        return {"changed": True, "file": p.name}

    @app.get("/lab/kb/check")
    async def kb_check() -> dict:
        drift = index_drift(load_articles(state.kb_dir), state.indexed, INDEX_TAG)
        return {"in_sync": not any(drift.values()), **drift}

    @app.post("/lab/kb/reindex")
    async def kb_reindex() -> dict:
        return {"indexed_articles": state.reindex()}


def build(base_url: str = f"http://127.0.0.1:{PORT}", kb_dir: Path | None = None,
          model_timeout: float = 2.0) -> tuple[FastAPI, LabState]:
    """The simulator app. `base_url` is where it will listen: the agent calls its fakes through it."""
    if kb_dir is None:
        kb_dir = Path(tempfile.mkdtemp(prefix="hefstai-sim-kb-"))
        for p in (ROOT / "kb" / "articles").glob("*.md"):
            shutil.copy(p, kb_dir / p.name)
    state = LabState(kb_dir)
    state.reindex()
    # the token goes only to the fake Chatwoot in this process
    settings = Settings(chatwoot_base_url=f"{base_url}/fake/chatwoot", chatwoot_account_id=1,
                        chatwoot_bot_token="sim", chatwoot_webhook_secret=AGENT_SECRET,  # noqa: S106  # nosec B106
                        min_similarity=0.3)
    # production uses timeout=30 and max_retries=2; a short timeout keeps the timeout incident under 10 s
    client = anthropic.AsyncAnthropic(api_key="sim-not-a-real-key", base_url=f"{base_url}/fake/anthropic",
                                      timeout=model_timeout, max_retries=2)
    agent = SupportAgent(settings, state.search, Answerer("claude-haiku-5-5", 1024, "low", client=client),
                         ChatwootClient(settings.chatwoot_base_url, 1, "sim", retry=RetryPolicy(base_seconds=0.2)))
    app = create_app(agent)
    add_fake_upstreams(app, state)
    add_lab_routes(app, state, base_url)
    handler = _Capture(state)
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    return app, state


def main() -> None:
    import uvicorn

    app, state = build()
    print(f"incident simulator on http://127.0.0.1:{PORT} (knowledge base copy: {state.kb_dir})")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
