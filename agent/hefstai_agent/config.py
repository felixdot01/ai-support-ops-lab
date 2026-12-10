"""Settings from environment variables. Secrets have no defaults and are never logged."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"{name} is not set. See agent/.env.example.")
    return value


@dataclass(frozen=True)
class Settings:
    # Chatwoot
    chatwoot_base_url: str
    chatwoot_account_id: int
    chatwoot_bot_token: str = field(repr=False)
    chatwoot_webhook_secret: str = field(repr=False)
    # Model
    answer_model: str = "claude-haiku-5-5"
    max_tokens: int = 2048
    effort: str = "low"
    # Triage and routing (off by default; team ids empty = the team is not assigned)
    triage_enabled: bool = False
    triage_model: str = "claude-haiku-5-5"
    triage_max_tokens: int = 1024
    triage_timeout_seconds: float = 8.0
    triage_price_input_per_mtok: float = 0.10
    triage_price_output_per_mtok: float = 0.50
    team_ids: dict[str, int] = field(default_factory=dict)
    # LangGraph support flow (off by default: the linear flow of Labs 2 and 3 stays in use)
    graph_enabled: bool = False
    verifier_model: str = "claude-sonnet-5-5"
    verifier_max_tokens: int = 1024
    verifier_timeout_seconds: float = 20.0
    verifier_price_input_per_mtok: float = 2.00
    verifier_price_output_per_mtok: float = 10.00
    # Langfuse traces (keys LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL are read by the SDK)
    langfuse_enabled: bool = False
    langfuse_environment: str = "production"
    # Business API (refund requests in the graph flow; empty = no refund request is created)
    bizapi_base_url: str = ""
    bizapi_api_key: str = field(default="", repr=False)
    bizapi_inbox_id: int | None = None  # the widget inbox that enforces identity validation; unset = no customer id
    # Retrieval and escalation
    retrieval_k: int = 5
    min_similarity: float = 0.34
    # Abuse and cost limits
    max_replies_per_conversation_per_hour: int = 10
    max_replies_per_hour: int = 60
    daily_budget_usd: float = 0.50
    price_input_per_mtok: float = 0.10
    price_output_per_mtok: float = 0.50
    # Webhook
    signature_tolerance_seconds: int = 300
    max_body_bytes: int = 65536
    queue_size: int = 100
    # Reliability (Lab 7)
    http_retry_attempts: int = 3           # Chatwoot and business API calls, first try included
    http_retry_base_seconds: float = 0.5   # backoff cap of the first retry; doubles, at most 4 s
    shutdown_drain_seconds: float = 8.0    # on docker stop, time to finish queued messages (Docker waits 10 s)
    # Support events (Lab 9; empty = off): SQLite file with one row per handled message, no customer text
    events_db_path: str = ""


def _team_ids(env) -> dict[str, int]:
    ids = {}
    for team in ("billing", "technical", "account"):
        value = env(f"CHATWOOT_TEAM_ID_{team.upper()}", "").strip()
        if value:
            ids[team] = int(value)
    return ids


def load_settings() -> Settings:
    _required("ANTHROPIC_API_KEY")  # read by the SDK itself; checked here so the service fails fast
    env = os.environ.get
    return Settings(
        chatwoot_base_url=env("CHATWOOT_BASE_URL", "http://127.0.0.1:3000").rstrip("/"),
        chatwoot_account_id=int(_required("CHATWOOT_ACCOUNT_ID")),
        chatwoot_bot_token=_required("CHATWOOT_BOT_TOKEN"),
        chatwoot_webhook_secret=_required("CHATWOOT_WEBHOOK_SECRET"),
        answer_model=env("ANSWER_MODEL", "claude-haiku-5-5"),
        max_tokens=int(env("ANSWER_MAX_TOKENS", "2048")),
        effort=env("ANSWER_EFFORT", "low"),
        triage_enabled=env("TRIAGE_ENABLED", "false").strip().lower() in ("1", "true", "yes"),
        triage_model=env("TRIAGE_MODEL", "claude-haiku-5-5"),
        triage_max_tokens=int(env("TRIAGE_MAX_TOKENS", "1024")),
        triage_timeout_seconds=float(env("TRIAGE_TIMEOUT_SECONDS", "8")),
        triage_price_input_per_mtok=float(env("TRIAGE_PRICE_INPUT_PER_MTOK", "0.10")),
        triage_price_output_per_mtok=float(env("TRIAGE_PRICE_OUTPUT_PER_MTOK", "0.50")),
        team_ids=_team_ids(env),
        graph_enabled=env("GRAPH_ENABLED", "false").strip().lower() in ("1", "true", "yes"),
        verifier_model=env("VERIFIER_MODEL", "claude-sonnet-5-5"),
        verifier_max_tokens=int(env("VERIFIER_MAX_TOKENS", "1024")),
        verifier_timeout_seconds=float(env("VERIFIER_TIMEOUT_SECONDS", "20")),
        verifier_price_input_per_mtok=float(env("VERIFIER_PRICE_INPUT_PER_MTOK", "2.00")),
        verifier_price_output_per_mtok=float(env("VERIFIER_PRICE_OUTPUT_PER_MTOK", "10.00")),
        langfuse_enabled=env("LANGFUSE_ENABLED", "false").strip().lower() in ("1", "true", "yes"),
        langfuse_environment=env("LANGFUSE_ENVIRONMENT", "production"),
        bizapi_base_url=env("BIZAPI_BASE_URL", "").rstrip("/"),
        bizapi_api_key=env("BIZAPI_API_KEY", ""),
        bizapi_inbox_id=int(env("BIZAPI_INBOX_ID", "").strip()) if env("BIZAPI_INBOX_ID", "").strip() else None,
        retrieval_k=int(env("RETRIEVAL_K", "5")),
        min_similarity=float(env("MIN_SIMILARITY", "0.34")),
        max_replies_per_conversation_per_hour=int(env("MAX_REPLIES_PER_CONVERSATION_PER_HOUR", "10")),
        max_replies_per_hour=int(env("MAX_REPLIES_PER_HOUR", "60")),
        daily_budget_usd=float(env("DAILY_BUDGET_USD", "0.50")),
        price_input_per_mtok=float(env("PRICE_INPUT_PER_MTOK", "0.10")),
        price_output_per_mtok=float(env("PRICE_OUTPUT_PER_MTOK", "0.50")),
        signature_tolerance_seconds=int(env("SIGNATURE_TOLERANCE_SECONDS", "300")),
        max_body_bytes=int(env("MAX_BODY_BYTES", "65536")),
        queue_size=int(env("QUEUE_SIZE", "100")),
        http_retry_attempts=max(1, int(env("HTTP_RETRY_ATTEMPTS", "3"))),
        http_retry_base_seconds=float(env("HTTP_RETRY_BASE_SECONDS", "0.5")),
        shutdown_drain_seconds=float(env("SHUTDOWN_DRAIN_SECONDS", "8")),
        events_db_path=env("EVENTS_DB_PATH", "").strip(),
    )
