import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "rag"))

from hefstai_agent.config import Settings  # noqa: E402
from hefstai_agent.llm import AnswerResult, LLMOutcome  # noqa: E402


@dataclass
class Hit:
    article_id: str
    title: str
    heading: str
    content: str
    sensitive: bool
    source_path: str
    similarity: float


REFUND = Hit("refund-policy", "Refund policy", "14-day refund", "Full refund within 14 days.", True, "05.md", 0.62)
PRICING = Hit("plans-and-pricing", "Plans and pricing", "Plan overview", "Pro costs EUR 19.", False, "02.md", 0.71)
CREDITS = Hit("ai-credits-and-usage-limits", "AI credits and usage limits", "When do credits reset?", "No rollover.", False, "03.md", 0.55)


class FakeAnswerer:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    async def answer(self, question, hits):
        self.calls += 1
        return LLMOutcome(self.result, 900, 120, self.error)


class FakeChatwoot:
    def __init__(self):
        self.sent, self.handoffs = [], []

    async def send_message(self, conversation_id, content, private=False):
        self.sent.append((conversation_id, content, private))

    async def hand_off(self, conversation_id):
        self.handoffs.append(conversation_id)


def answer(**overrides):
    base = dict(language="en", answer="The Pro plan costs EUR 19 per user per month.", cited_article_ids=["plans-and-pricing"],
                grounded=True, needs_human=False, is_complaint=False, handoff_summary="Asks about Pro pricing.")
    base.update(overrides)
    return AnswerResult(**base)


@pytest.fixture
def settings():
    return Settings(chatwoot_base_url="http://chatwoot.test", chatwoot_account_id=1,
                    chatwoot_bot_token="test-token", chatwoot_webhook_secret="test-secret", min_similarity=0.40)
