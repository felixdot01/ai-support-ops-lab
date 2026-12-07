"""Portuguese and English across the graph flow: detection, hand-off copy, refund copy, source label."""
import asyncio
from dataclasses import replace

import pytest
from conftest import PRICING, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result

from hefstai_agent.policy import REFUND_MESSAGE, asks_for_human, handoff_reply
from hefstai_agent.service import IncomingMessage, SupportAgent


@pytest.mark.parametrize("text", [
    "Quero falar com a equipe", "Quero falar com um gerente", "preciso de uma pessoa", "Prefiro um atendente",
    "Quero atendimento humano", "me passa pra um atendente", "Me transfira para uma pessoa por favor",
    "Can I speak to a manager?", "talk with your supervisor", "I need a human agent", "I want a human being",
])
def test_more_human_request_phrasings(text):
    assert asks_for_human(text)


@pytest.mark.parametrize("text", [
    "Quanto custa o plano Pro?", "Como altero minha senha?", "Meu gerente de projetos usa o Slack?",
    "How do I add a manager role to the workspace?", "Posso falar sobre o plano Business?",
])
def test_ordinary_messages_are_not_human_requests(text):
    assert not asks_for_human(text)


def test_handoff_reply_copy():
    assert handoff_reply("pt", "low_confidence").startswith("Obrigado pela mensagem")
    assert handoff_reply("en", "low_confidence").startswith("Thanks for your message")
    assert handoff_reply("other", "low_confidence") == handoff_reply("en", "low_confidence")
    assert handoff_reply("pt", "refund_request") == REFUND_MESSAGE["pt"]
    assert "(ref_0007)" in handoff_reply("pt", "refund_over_limit", "ref_0007")
    assert "(ref_0007)" in handoff_reply("en", "refund_request", "ref_0007")


@pytest.mark.parametrize("lang,must_say", [("pt", "não consigo aprovar nem emitir"), ("en", "can't approve or issue")])
def test_refund_copy_never_promises_a_refund(lang, must_say):
    for msg in (handoff_reply(lang, "refund_request"), handoff_reply(lang, "refund_request", "ref_1")):
        assert must_say in msg
        assert "aprovado" not in msg.lower() and "approved" not in msg.lower() and "will be refunded" not in msg


def make(settings, triage=None, result=None, hits=(PRICING,)):
    settings = replace(settings, graph_enabled=True, triage_enabled=triage is not None)
    chat = FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: list(hits), FakeAnswerer(result or answer()), chat,
                         FakeTriager(triage) if triage else None, verifier=FakeVerifier())
    return agent, chat


def run(agent, text):
    return asyncio.run(agent.handle(IncomingMessage(7, 100, text)))


def customer_copy(chat):
    return chat.sent[0][1]


def test_portuguese_customer_gets_portuguese_hand_off_and_english_note(settings):
    agent, chat = make(settings)
    run(agent, "Quero falar com um atendente")
    assert customer_copy(chat).startswith("Obrigado pela mensagem")
    assert chat.sent[1][1].startswith("Bot hand-off. Reason: human requested.")  # staff notes are English


def test_triage_language_beats_the_word_list_guess(settings):
    agent, chat = make(settings, triage=triage_result(language="pt", category="privacy_data", team="account"))
    run(agent, "GDPR deletion")  # no Portuguese words for the guess to find
    assert customer_copy(chat).startswith("Obrigado pela mensagem")


def test_english_customer_with_english_triage(settings):
    agent, chat = make(settings, triage=triage_result(language="en", category="privacy_data", team="account"))
    run(agent, "Please delete my data")
    assert customer_copy(chat).startswith("Thanks for your message")


def test_other_language_falls_back_to_the_guess_then_english(settings):
    agent, chat = make(settings, triage=triage_result(language="other", category="privacy_data", team="account"))
    run(agent, "Necesito borrar mis datos")
    assert customer_copy(chat).startswith("Thanks for your message")
    agent2, chat2 = make(settings, triage=triage_result(language="other", category="privacy_data", team="account"))
    run(agent2, "Preciso apagar meus dados, não quero mais a conta")
    assert customer_copy(chat2).startswith("Obrigado pela mensagem")  # Portuguese guess survives "other"


def test_mixed_language_message_uses_the_majority(settings):
    agent, chat = make(settings)
    run(agent, "Oi, quero falar com um atendente about my invoice")
    assert customer_copy(chat).startswith("Obrigado pela mensagem")


def test_portuguese_refund_message_and_note(settings):
    agent, chat = make(settings, triage=triage_result(language="pt", category="refund", intent="action_request"))
    d = run(agent, "Quero reembolso da fatura inv_1001")
    assert d.reason == "refund_request" and "não consigo aprovar" in customer_copy(chat)
    assert "ref_" not in customer_copy(chat)  # no business API configured in this test: no reference to quote


def test_portuguese_answer_keeps_the_portuguese_source_label(settings):
    agent, chat = make(settings, result=answer(language="pt", answer="O plano Pro custa EUR 19 por usuário."))
    run(agent, "Quanto custa o plano Pro?")
    assert chat.sent[0][1].endswith("Fonte: Plans and pricing")


def test_model_language_other_keeps_the_detected_language(settings):
    agent, chat = make(settings, result=answer(language="other", answer="Pro costs EUR 19."))
    run(agent, "How much is the Pro plan?")
    assert chat.sent[0][1].endswith("Source: Plans and pricing")


class OpenedRefund:
    async def create_refund_request(self, customer_id, invoice_id, reason):
        return {"id": "ref_0042", "invoice_id": invoice_id, "amount_eur": 57.0}


@pytest.mark.parametrize("lang,text,fragment", [
    ("pt", "Quero reembolso da fatura inv_1001", "Registrei o seu pedido (ref_0042)"),
    ("en", "Please refund invoice inv_1001", "I've registered your request (ref_0042)"),
])
def test_refund_reply_quotes_the_request_reference(settings, lang, text, fragment):
    settings = replace(settings, graph_enabled=True, triage_enabled=True)
    chat = FakeChatwoot()
    triage = triage_result(language=lang, category="refund", intent="action_request")
    agent = SupportAgent(settings, lambda q, k: [PRICING], FakeAnswerer(answer()), chat, FakeTriager(triage),
                         verifier=FakeVerifier(), bizapi=OpenedRefund())
    d = asyncio.run(agent.handle(IncomingMessage(7, 100, text, "cus_001")))
    assert d.reason == "refund_over_limit" and fragment in chat.sent[0][1]
    assert "approved" not in chat.sent[0][1].lower() and "aprovado" not in chat.sent[0][1].lower()
