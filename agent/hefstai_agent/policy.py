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

# Characters used in Portuguese but not in English, and common words of each language.
PT_CHARS = re.compile(r"[ãõçâêôáéíóúà]")
PT_WORDS = frozenset(
    "nao voce voces obrigado obrigada quero preciso como minha meu conta ola reembolso senha plano planos "
    "qual quais quanto quando onde porque por para pra com sem uma um uns umas do da dos das no na nos nas "
    "em ao aos que eu ele ela tem tenho sao esta estou isso esse essa amanha hoje ontem fazer pode posso".split()
)
EN_WORDS = frozenset(
    "the a an is are was were do does did can could would should i you my your we our it this that what "
    "how when where why which for with without to of in on at from get have has need want please".split()
)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def asks_for_human(text: str) -> bool:
    return bool(_HUMAN_RE.search(normalize(text)))


def guess_language(text: str) -> str:
    """Pick the hand-off language: Portuguese if the text has Portuguese-only characters
    or more Portuguese than English common words, otherwise English."""
    if PT_CHARS.search(text.lower()):
        return "pt"
    words = re.findall(r"[a-z]+", normalize(text))
    pt = sum(w in PT_WORDS for w in words)
    en = sum(w in EN_WORDS for w in words)
    return "pt" if pt > en else "en"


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
