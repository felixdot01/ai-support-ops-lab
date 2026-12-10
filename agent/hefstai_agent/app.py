"""HTTP entry point. Only POST /hooks/chatwoot is meant to be reachable through Caddy."""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import FastAPI, Request, Response

from .security import SeenKeys, verify_signature
from .service import SupportAgent, parse_event

log = logging.getLogger("hefstai_agent")


def create_app(agent: SupportAgent) -> FastAPI:
    s = agent.s
    queue: asyncio.Queue = asyncio.Queue(maxsize=s.queue_size)
    seen = SeenKeys()
    busy = [0]  # 1 while the worker handles a message

    async def worker() -> None:
        while True:
            msg = await queue.get()
            busy[0] = 1
            try:
                await agent.handle(msg)
            except Exception as e:
                log.error(json.dumps({"worker_error": type(e).__name__, "conversation": msg.conversation_id}))
            finally:
                busy[0] = 0
                queue.task_done()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(worker())
        yield
        await drain(queue, lambda: queue.qsize() + busy[0], s.shutdown_drain_seconds)
        task.cancel()
        agent.tracer.shutdown()  # flush pending traces

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.queue = queue

    @app.post("/hooks/chatwoot")
    async def chatwoot_hook(request: Request) -> Response:
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > s.max_body_bytes:
            return Response(status_code=413)
        body = await request.body()
        if len(body) > s.max_body_bytes:
            return Response(status_code=413)
        if not verify_signature(
            s.chatwoot_webhook_secret, body,
            request.headers.get("x-chatwoot-timestamp"), request.headers.get("x-chatwoot-signature"),
            s.signature_tolerance_seconds,
        ):
            log.warning(json.dumps({"rejected": "bad_signature"}))
            return Response(status_code=401)
        try:
            payload = json.loads(body)
        except ValueError:
            return Response(status_code=400)
        msg = parse_event(payload, s.bizapi_inbox_id) if isinstance(payload, dict) else None
        if msg is None:
            return Response(status_code=204)
        if seen.seen_before(f"message:{msg.message_id}"):
            return Response(status_code=204)
        try:
            queue.put_nowait(msg)
        except asyncio.QueueFull:
            return Response(status_code=429)  # Chatwoot retries 429
        return Response(status_code=202)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "queued": queue.qsize()}

    return app


async def drain(queue: asyncio.Queue, pending_count, seconds: float) -> int:
    """On shutdown (docker stop sends SIGTERM, then waits 10 s), let the worker finish the queued messages.

    Chatwoot already got 202 for them and will not send them again, so a message still queued when the process
    ends is lost: it is logged by count, and the conversation stays with the bot until the customer writes again.
    Returns how many were left.
    """
    pending = pending_count()  # queued + the one in progress
    if pending:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(queue.join(), seconds)
    left = pending_count()
    log.info(json.dumps({"shutdown": "drained" if not left else "timeout", "pending": pending, "left": left}))
    return left


def warm_up(search, graph_enabled: bool) -> None:
    """Load the embedding model and prove the search works before the first customer message. With the graph
    flow on, a database that has not been indexed since Lab 4 has no `tsv` column: say what to do, loudly."""
    try:
        search("warm-up", 1)
    except Exception as e:
        if graph_enabled and "tsv" in str(e):
            raise SystemExit("GRAPH_ENABLED needs the keyword index (column kb_chunks.tsv). Run the indexer once: "
                             "docker compose run --rm rag hefstai_rag.ingest (from the rag directory).") from e
        raise


def build_app() -> FastAPI:
    """Production wiring, used by uvicorn: `uvicorn hefstai_agent.app:build_app --factory`."""
    from hefstai_rag.search import retrieve, retrieve_hybrid

    from .chatwoot import ChatwootClient
    from .config import load_settings
    from .events import build_event_store
    from .llm import Answerer
    from .bizapi import BizApiClient
    from .tracing import build_tracer
    from .groundedness import Verifier
    from .retry import RetryPolicy
    from .triage import Triager

    import os

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not os.environ.get("KB_DATABASE_URL") and os.environ.get("KB_DB_PASSWORD"):
        # same least-privilege role as the indexer (rag/.env); read-only use here
        os.environ["KB_DATABASE_URL"] = (
            f"postgresql://kb_app:{os.environ['KB_DB_PASSWORD']}@127.0.0.1:5432/hefstai_kb"
        )
    s = load_settings()
    tracer = build_tracer(s, os.environ)
    retry = RetryPolicy(attempts=s.http_retry_attempts, base_seconds=s.http_retry_base_seconds)
    search = retrieve_hybrid if s.graph_enabled else retrieve  # the graph flow uses vector + keyword search
    warm_up(search, s.graph_enabled)
    agent = SupportAgent(
        s,
        search,
        Answerer(s.answer_model, s.max_tokens, s.effort),
        ChatwootClient(s.chatwoot_base_url, s.chatwoot_account_id, s.chatwoot_bot_token, retry=retry),
        triager=Triager(s.triage_model, s.triage_max_tokens) if s.triage_enabled else None,
        verifier=Verifier(s.verifier_model, s.verifier_max_tokens) if s.graph_enabled else None,
        tracer=tracer,
        events=build_event_store(s.events_db_path),
        bizapi=BizApiClient(s.bizapi_base_url, s.bizapi_api_key, retry=retry) if s.graph_enabled and s.bizapi_base_url and s.bizapi_api_key else None,
    )
    return create_app(agent)
