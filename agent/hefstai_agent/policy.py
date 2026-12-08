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
    r"\bfalar com (alguem|uma pessoa|um atendente|o suporte|um humano|a equipe|o time|um gerente)\b",
    r"\b(quero|preciso de|prefiro) (um|uma) (atendente|pessoa|humano|gerente)\b", r"\batendimento humano\b",
    r"\bme (passa|passe|transfere|transfira|encaminha|encaminhe) (para|pra) (um|uma|o|a) (atendente|pessoa|humano|suporte|gerente|equipe)\b",
    r"\b(speak|talk) (to|with) (a |the |your )?(manager|supervisor)\b", r"\bhuman (being|agent)\b",
]
_HUMAN_RE = re.compile("|".join(HUMAN_REQUEST_PATTERNS))

# The customer reports that someone else got into the account (English and Portuguese, matched without accents).
# A security issue always goes to a person, and this check does not depend on the triage model: in the first
# paid run the triage filed "someone hacked my account" under account_access, so only the anger rule caught it.
COMPROMISE_PATTERNS = [
    r"\bhacked\b", r"\ba hacker (got|has|is|took|accessed)\b", r"\bunauthori[sz]ed (access|login|logins|sign[- ]?ins?)\b",
    r"\b(logins?|sign[- ]?ins?|sessions?|devices?) (that )?(i|we) (do not|don'?t|did not|didn'?t) recogni[sz]e\b",
    r"\bsomeone (else )?(has )?(logged|logs|is logging|got|get|broke|accessed|is using) (in|into|my account)",
    r"\b(account|password) (was |has been |is )?(compromised|stolen|taken over)\b", r"\baccount takeover\b",
    r"\b(hackead[oa]s?|hackearam|invadid[oa]|invadiram)\b",
    r"\bacessos? (nao autorizados?|que (eu )?nao reconhec[oe])\b",
    r"\b(logins?|acessos?|sessoes|dispositivos) que (eu )?nao (reconheco|fiz)\b",
    r"\balguem (entrou|acessou|esta acessando|esta usando|logou|invadiu)( (na|a|em))? minha conta\b",
    r"\b(conta|senha) (foi )?(roubada|vazada|comprometida)\b",
]
_COMPROMISE_RE = re.compile("|".join(COMPROMISE_PATTERNS))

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


def reports_compromise(text: str) -> bool:
    return bool(_COMPROMISE_RE.search(normalize(text)))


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

# Refund requests: the bot says plainly that it cannot approve them and that a person decides.
REFUND_MESSAGE = {
    "en": (
        "Thanks for your message. I can't approve or issue refunds myself: a person from our billing team reviews "
        "every refund request. I've passed this conversation to them, and they will reply here as soon as possible "
        "(Monday to Friday, 08:00 to 18:00 CET)."
    ),
    "pt": (
        "Obrigado pela mensagem. Eu não consigo aprovar nem emitir reembolsos: uma pessoa da nossa equipe de cobrança "
        "analisa todos os pedidos. Passei esta conversa para ela, que vai responder aqui assim que possível "
        "(segunda a sexta, das 08:00 às 18:00 CET)."
    ),
}
REFUND_REQUEST_MESSAGE = {
    "en": REFUND_MESSAGE["en"].replace("I've passed this conversation to them", "I've registered your request ({ref}) and passed this conversation to them"),
    "pt": REFUND_MESSAGE["pt"].replace("Passei esta conversa para ela", "Registrei o seu pedido ({ref}) e passei esta conversa para ela"),
}
REFUND_REASONS = frozenset({"refund_request", "refund_over_limit"})


def handoff_reply(lang: str, reason: str, refund_ref: str | None = None) -> str:
    """Message to the customer for a hand-off. Any language other than Portuguese gets English."""
    lang = "pt" if lang == "pt" else "en"
    if reason in REFUND_REASONS:
        if refund_ref:
            return REFUND_REQUEST_MESSAGE[lang].format(ref=refund_ref)
        return REFUND_MESSAGE[lang]
    return HANDOFF_MESSAGE[lang]


@dataclass
class Decision:
    action: str  # "answer" or "escalate"
    reason: str
    reply: str = ""
    cited: list[str] = field(default_factory=list)
