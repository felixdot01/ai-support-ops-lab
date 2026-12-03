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
    max_tokens: int = 1024
    effort: str = "low"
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


def load_settings() -> Settings:
    _required("ANTHROPIC_API_KEY")  # read by the SDK itself; checked here so the service fails fast
    env = os.environ.get
    return Settings(
        chatwoot_base_url=env("CHATWOOT_BASE_URL", "http://127.0.0.1:3000").rstrip("/"),
        chatwoot_account_id=int(_required("CHATWOOT_ACCOUNT_ID")),
        chatwoot_bot_token=_required("CHATWOOT_BOT_TOKEN"),
        chatwoot_webhook_secret=_required("CHATWOOT_WEBHOOK_SECRET"),
        answer_model=env("ANSWER_MODEL", "claude-haiku-5-5"),
        max_tokens=int(env("ANSWER_MAX_TOKENS", "1024")),
        effort=env("ANSWER_EFFORT", "low"),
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
    )
