import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "rag"))

from hefstai_agent.config import Settings  # noqa: E402
from hefstai_agent.groundedness import Groundedness, GroundednessOutcome  # noqa: E402
from hefstai_agent.llm import AnswerResult, LLMOutcome  # noqa: E402
from hefstai_agent.triage import Triage, TriageOutcome  # noqa: E402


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


class FakeTriager:
    def __init__(self, result=None, error=None, exc=None, delay=0.0):
        self.result, self.error, self.exc, self.delay, self.calls = result, error, exc, delay, []

    async def classify(self, text):
        self.calls.append(text)
        if self.delay:
            import asyncio
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return TriageOutcome(self.result, 500, 60, 120, self.error)


def triage_result(**overrides):
    base = dict(language="en", intent="question", category="plans_pricing", urgency="low",
                sentiment="neutral", team="billing")
    base.update(overrides)
    return Triage(**base)


class FakeVerifier:
    """Stands in for the groundedness check. Default: a clean "supported" verdict."""

    def __init__(self, verdict="supported", claims=(), error=None, exc=None):
        self.verdict, self.claims, self.error, self.exc, self.calls = verdict, list(claims), error, exc, []

    async def verify(self, question, draft, sections):
        self.calls.append((question, draft, [s.article_id for s in sections]))
        if self.exc:
            raise self.exc
        if self.error:
            return GroundednessOutcome(None, 0, 0, 5, self.error)
        return GroundednessOutcome(Groundedness(verdict=self.verdict, unsupported_claims=self.claims), 800, 30, 120)


class FakeChatwoot:
    def __init__(self, fail=()):
        self.sent, self.handoffs, self.calls, self.fail = [], [], [], set(fail)

    def _record(self, name, *args):
        self.calls.append((name, *args))
        if name in self.fail:
            raise RuntimeError(f"{name} failed")

    async def add_labels(self, conversation_id, labels):
        self._record("labels", conversation_id, labels)

    async def set_priority(self, conversation_id, priority):
        self._record("priority", conversation_id, priority)

    async def assign_team(self, conversation_id, team_id):
        self._record("team", conversation_id, team_id)

    async def send_message(self, conversation_id, content, private=False):
        self.calls.append(("send", conversation_id, private))
        if ("note" if private else "reply") in self.fail:
            raise RuntimeError("send failed")
        self.sent.append((conversation_id, content, private))

    async def hand_off(self, conversation_id):
        self.calls.append(("hand_off", conversation_id))
        if "hand_off" in self.fail:
            raise RuntimeError("hand_off failed")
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
