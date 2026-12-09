"""Account questions answered from the business API with fixed templates (Lab 6).

"How many credits do I have left?" is a question about facts in the customer's account, not about the help
center. The reply is built here from the API's numbers and dates: no model writes it, so no number can be
invented and the groundedness check is not needed. Only a verified contact gets account data (see
service.verified_customer_id); anyone else is asked to sign in.

Detection is a short EN/PT phrase list on purpose: a miss falls back to the normal flow (help center or a
person), while a question about changing the plan, a refund or a wrong charge never matches.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from .bizapi import INVOICE_ID
from .policy import SOURCE_LABEL, normalize

ACCOUNT_TIMEOUT = 5.0
MAX_INVOICES = 3
TOPICS = ("credits", "plan", "renewal", "invoices")  # reply order

# phrases on normalized text (lower case, no accents); each one asks about the customer's own account
TOPIC_PATTERNS = {
    "credits": [
        r"\bhow (many|much) (ai )?credits? (do|have) (i|we)\b",
        r"\bhow (many|much) (ai )?credits? (are |is )?(left|remaining)\b",
        r"\b(my|our) (ai )?credits? (balance|usage)\b",
        r"\bcredits? (do )?(i|we) have left\b",
        r"\bquantos creditos (eu )?(ainda )?(tenho|temos|me restam|nos restam|restam|sobraram|sobram)\b",
        r"\b(meu|nosso) (saldo|uso|consumo) de creditos\b",
        r"\bsaldo de creditos\b",
        r"\bcreditos (restantes|disponiveis|que (me|nos) restam)\b",
    ],
    "plan": [
        r"\b(what|which) (is |'s )?(my|our) (current )?(plan|subscription)\b",
        r"\bwhat'?s (my|our) (current )?(plan|subscription)\b",
        r"\bwhich plan (am i|are we) on\b",
        r"\bhow many seats (do )?(i|we) have\b",
        r"\bqual (e )?(o )?(meu|nosso) plano\b",
        r"\b(em )?que plano (eu )?(estou|estamos)\b",
        r"\bquantos assentos (eu )?(tenho|temos)\b",
    ],
    "renewal": [
        r"\bwhen (does|will|is) (my|our) (plan|subscription)( renew| due)?\b",
        r"\b(my|our) (next )?(renewal|billing) date\b",
        r"\bwhen (is|will be) (my|our) next (charge|payment|renewal)\b",
        r"\bquando (o )?(meu|nosso) plano (renova|vence)\b",
        r"\bquando renova (o )?(meu|nosso) plano\b",
        r"\b(meu|nosso) plano\b.{0,40}\bquando (ele )?(renova|vence)\b",
        r"\b(minha|nossa) (data de )?(renovacao|proxima cobranca)\b",
        r"\bquando (e |sera )?(a )?(minha|nossa) proxima cobranca\b",
    ],
    "invoices": [
        r"\b(my|our) (last|latest|recent) (invoices?|bills?)\b",
        r"\b(show|list|see) (me )?(my|our) (invoices?|bills?)\b",
        r"\b(minhas|nossas) (ultimas )?faturas\b",
        r"\b(minha|nossa) (ultima )?fatura\b",
    ],
}
_TOPIC_RES = {topic: re.compile("|".join(p)) for topic, p in TOPIC_PATTERNS.items()}
# Not a status lookup: changing or cancelling is a how-to (help center) or an action (a person); a refund or a
# problem with a charge goes to the policy rules and a person, even when triage is off.
_NOT_STATUS_RE = re.compile(
    r"\b(change|upgrade|downgrade|cancel|switch|buy|add|remove|refund|wrong|incorrect|error|duplicated?|twice|"
    r"double|unauthori[sz]ed|dispute|mudar|trocar|alterar|cancelar|comprar|adicionar|remover|aumentar|diminuir|"
    r"reembolso|estorno|errad[oa]s?|erro|duplicad[oa]s?|duas vezes|indevid[oa]s?|contestar)\b")


def account_topics(text: str) -> list[str]:
    """The account facts the customer asks about, in reply order. Empty = not an account status question."""
    t = normalize(text)
    if _NOT_STATUS_RE.search(t):
        return []
    return [topic for topic in TOPICS if _TOPIC_RES[topic].search(t)]


@dataclass
class AccountFacts:
    plan: dict | None = None
    usage: dict | None = None
    invoices: list | None = None


async def fetch_facts(biz, customer_id: str, topics: list[str]) -> AccountFacts:
    """Only the endpoints the topics need, together, with one timeout. Any failure raises: a partial answer about
    someone's account is worse than a hand-off."""
    calls = {}
    if "credits" in topics:
        calls["usage"] = biz.usage(customer_id)
    if "plan" in topics or "renewal" in topics:
        calls["plan"] = biz.plan(customer_id)
    if "invoices" in topics:
        calls["invoices"] = biz.invoices(customer_id)
    results = await asyncio.wait_for(asyncio.gather(*calls.values()), ACCOUNT_TIMEOUT)
    return AccountFacts(**dict(zip(calls, results)))


TEXT = {
    "en": {
        "intro": "Here is what your account shows:",
        "credits": "AI credits: {used} used of {allowance} this period, {remaining} left.",
        "over_limit": "You have reached your credit limit for this period.",
        "plan": "Plan: {plan_name}, {seats} {seat_word}, billed {period}, EUR {price} per user.",
        "seat": ("seat", "seats"),
        "period": {"monthly": "monthly", "annual": "annually"},
        "renewal": "Next renewal: {date}.",
        "invoices": "Latest invoices:",
        "no_invoices": "No invoices yet.",
        "invoice": "- {id}, {date}, EUR {amount}, {status}",
        "status": {"paid": "paid", "failed": "payment failed", "open": "open"},
        "outro": "This comes straight from your account. To change something, just ask and I will bring in a person.",
        "source": "your Hefstai account",
        "sign_in": "I can show account details only to customers signed in to Hefstai. Please sign in and open the "
                   "chat from there, or ask to talk to a person.",
    },
    "pt": {
        "intro": "Isto é o que aparece na sua conta:",
        "credits": "Créditos de IA: {used} usados de {allowance} neste período, restam {remaining}.",
        "over_limit": "Você atingiu o limite de créditos deste período.",
        "plan": "Plano: {plan_name}, {seats} {seat_word}, cobrança {period}, EUR {price} por usuário.",
        "seat": ("assento", "assentos"),
        "period": {"monthly": "mensal", "annual": "anual"},
        "renewal": "Próxima renovação: {date}.",
        "invoices": "Últimas faturas:",
        "no_invoices": "Ainda não há faturas.",
        "invoice": "- {id}, {date}, EUR {amount}, {status}",
        "status": {"paid": "paga", "failed": "pagamento recusado", "open": "em aberto"},
        "outro": "Esses dados vêm direto da sua conta. Para mudar algo, é só pedir que eu chamo uma pessoa.",
        "source": "sua conta Hefstai",
        "sign_in": "Só consigo mostrar dados da conta para clientes conectados à Hefstai. Entre na sua conta e abra "
                   "o chat por lá, ou peça para falar com uma pessoa.",
    },
}


def _lang(lang: str) -> str:
    return "pt" if lang == "pt" else "en"


def _int(n, lang: str) -> str:
    s = f"{int(n):,}"
    return s.replace(",", ".") if lang == "pt" else s


def _eur(x, lang: str) -> str:
    s = f"{float(x):,.2f}"
    return s.translate(str.maketrans(",.", ".,")) if lang == "pt" else s


def _date(iso: str, lang: str) -> str:
    y, m, d = str(iso)[:10].split("-")
    return f"{d}/{m}/{y}" if lang == "pt" else f"{y}-{m}-{d}"


def sign_in_reply(lang: str) -> str:
    return TEXT[_lang(lang)]["sign_in"]


def account_reply(lang: str, topics: list[str], facts: AccountFacts) -> str:
    """Fixed sentences filled with the API's values. Free text from the API (names, descriptions) is not used."""
    lang = _lang(lang)
    t = TEXT[lang]
    lines = [t["intro"]]
    if "credits" in topics:
        u = facts.usage
        lines.append(t["credits"].format(used=_int(u["credits_used"], lang), allowance=_int(u["credits_allowance"], lang),
                                         remaining=_int(u["credits_remaining"], lang)))
        if u.get("over_limit") is True:
            lines.append(t["over_limit"])
    if "plan" in topics:
        p = facts.plan
        seats = int(p["seats"])
        lines.append(t["plan"].format(plan_name=str(p["plan_name"])[:30], seats=seats, seat_word=t["seat"][seats != 1],
                                      period=t["period"].get(p["billing_period"], "-"),
                                      price=_eur(p["price_per_user_eur"], lang)))
    if "renewal" in topics:
        lines.append(t["renewal"].format(date=_date(facts.plan["renewal_date"], lang)))
    if "invoices" in topics:
        rows = (facts.invoices or [])[:MAX_INVOICES]
        lines.append(t["invoices"] if rows else t["no_invoices"])
        for i in rows:
            iid = i["id"] if isinstance(i.get("id"), str) and INVOICE_ID.fullmatch(i["id"]) else "-"
            lines.append(t["invoice"].format(id=iid, date=_date(i["issued"], lang), amount=_eur(i["amount_eur"], lang),
                                             status=t["status"].get(i["status"], "-")))
    lines.append(t["outro"])
    return "\n".join(lines) + f"\n\n{SOURCE_LABEL[lang]}: {t['source']}"
