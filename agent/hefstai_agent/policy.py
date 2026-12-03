"""Rules that decide whether the bot answers or hands the conversation to a person."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Explicit requests for a person, in English and Portuguese (matched without accents).
HUMAN_REQUEST_PATTERNS = [
    r"\bhuman\b", r"\breal person\b", r"\b(talk|speak|chat) (to|with) (a |an |someone|somebody|a person|an agent|support|staff)",
    r"\b(live|human) (agent|support)\b", r"\brepresentative\b",
    r"\bhumano\b", r"\batendente\b", r"\bpessoa (real|de verdade)\b",
    r"\bfalar com (alguem|uma pessoa|um atendente|o suporte|um humano)\b",
]
_HUMAN_RE = re.compile("|".join(HUMAN_REQUEST_PATTERNS))

PT_HINTS = re.compile(r"\b(nao|voce|voces|obrigad[oa]|quero|preciso|como|minha|meu|conta|ola|reembolso|senha|plano)\b")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def asks_for_human(text: str) -> bool:
    return bool(_HUMAN_RE.search(normalize(text)))


def guess_language(text: str) -> str:
    return "pt" if PT_HINTS.search(normalize(text)) else "en"


HANDOFF_MESSAGE = {
    "en": (
        "Thanks for your message. I've passed this conversation to our support team, "
        "and a person will reply here as soon as possible (Monday to Friday, 08:00 to 18:00 CET)."
    ),
    "pt": (
        "Obrigado pela mensagem. Passei esta conversa para a nossa equipe de suporte, "
        "e uma pessoa vai responder aqui assim que possível (segunda a sexta, das 08:00 às 18:00 CET)."
    ),
}
SOURCE_LABEL = {"en": "Source", "pt": "Fonte"}


@dataclass
class Decision:
    action: str  # "answer" or "escalate"
    reason: str
    reply: str = ""
    cited: list[str] = field(default_factory=list)
