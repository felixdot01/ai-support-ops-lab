import asyncio

import pytest
from conftest import CREDITS, PRICING, REFUND, FakeAnswerer, FakeChatwoot, answer

from hefstai_agent.policy import asks_for_human, guess_language, reports_compromise
from hefstai_agent.service import IncomingMessage, SupportAgent, parse_event


@pytest.mark.parametrize("text", [
    "Can I talk to a human?", "I want a real person", "speak with someone please", "HUMAN",
    "Quero falar com um atendente", "posso falar com alguém?", "Preciso de um humano",
])
def test_human_requests_are_detected(text):
    assert asks_for_human(text)


@pytest.mark.parametrize("text", ["How much is the Pro plan?", "Quanto custa o plano Pro?", "Is there an API?"])
def test_normal_questions_are_not_human_requests(text):
    assert not asks_for_human(text)


def test_language_guess():
    assert guess_language("Quanto custa o plano?") == "pt"
    assert guess_language("How much is the plan?") == "en"


def test_guess_language_without_obvious_keywords():
    assert guess_language("Qual a previsão do tempo amanhã em São Paulo?") == "pt"
    assert guess_language("qual o horario de atendimento") == "pt"
    assert guess_language("Can I get a refund for last month?") == "en"
    assert guess_language("What is the weather in Sao Paulo tomorrow?") == "en"
    assert guess_language("ok") == "en"


def run(agent, text, cid=7):
    return asyncio.run(agent.handle(IncomingMessage(cid, 100, text)))


def make(settings, hits, result=None, error=None):
    chat, ans = FakeChatwoot(), FakeAnswerer(result, error)
    return SupportAgent(settings, lambda q, k: hits, ans, chat), chat, ans


def test_grounded_answer_is_sent_with_source(settings):
    agent, chat, ans = make(settings, [PRICING, CREDITS], answer())
    d = run(agent, "How much is Pro?")
    assert d.action == "answer"
    assert chat.sent == [(7, "The Pro plan costs EUR 19 per user per month.\n\nSource: Plans and pricing", False)]
    assert chat.handoffs == []


def test_portuguese_answer_uses_portuguese_source_label(settings):
    agent, chat, _ = make(settings, [PRICING], answer(language="pt", answer="O Pro custa EUR 19."))
    run(agent, "Quanto custa o Pro?")
    assert chat.sent[0][1].endswith("Fonte: Plans and pricing")


def _assert_escalated(chat, cid=7):
    assert chat.handoffs == [cid]
    public, private = chat.sent
    assert not public[2] and private[2]
    assert private[1].startswith("Bot hand-off. Reason:")


def test_human_request_escalates_without_calling_claude(settings):
    agent, chat, ans = make(settings, [PRICING], answer())
    d = run(agent, "Quero falar com um atendente")
    assert d.reason == "human_requested" and ans.calls == 0
    _assert_escalated(chat)
    assert "equipe de suporte" in chat.sent[0][1]


def test_low_similarity_escalates_without_calling_claude(settings):
    weak = PRICING.__class__(**{**PRICING.__dict__, "similarity": 0.2})
    agent, chat, ans = make(settings, [weak], answer())
    assert run(agent, "What is the weather?").reason == "low_confidence"
    assert ans.calls == 0
    _assert_escalated(chat)


def test_sensitive_top_hit_escalates(settings):
    agent, chat, ans = make(settings, [REFUND, PRICING], answer())
    assert run(agent, "I want my money back").reason == "sensitive_topic"
    assert ans.calls == 0


def test_answer_citing_a_sensitive_article_escalates(settings):
    agent, chat, _ = make(settings, [PRICING, REFUND], answer(cited_article_ids=["refund-policy"]))
    assert run(agent, "Pro price and refunds?").reason == "sensitive_topic"


@pytest.mark.parametrize("overrides,reason", [
    ({"grounded": False, "answer": ""}, "not_grounded"),
    ({"cited_article_ids": ["made-up-article"]}, "not_grounded"),
    ({"cited_article_ids": []}, "not_grounded"),
    ({"needs_human": True}, "model_needs_human"),
    ({"is_complaint": True}, "complaint"),
])
def test_model_signals_escalate(settings, overrides, reason):
    agent, chat, _ = make(settings, [PRICING], answer(**overrides))
    assert run(agent, "How much is Pro?").reason == reason
    _assert_escalated(chat)
    assert "Summary:" in chat.sent[1][1]


def test_model_error_escalates(settings):
    agent, chat, _ = make(settings, [PRICING], None, error="api_connection")
    assert run(agent, "How much is Pro?").reason == "model_api_connection"
    _assert_escalated(chat)


def test_rate_limit_per_conversation(settings):
    from dataclasses import replace
    agent, chat, _ = make(replace(settings, max_replies_per_conversation_per_hour=1), [PRICING], answer())
    assert run(agent, "How much is Pro?").action == "answer"
    assert run(agent, "And Starter?").reason == "rate_limited"


def test_daily_budget_stops_model_calls(settings):
    from dataclasses import replace
    agent, chat, ans = make(replace(settings, daily_budget_usd=0.0), [PRICING], answer())
    assert run(agent, "How much is Pro?").reason == "daily_budget_reached"
    assert ans.calls == 0


def test_empty_message_escalates(settings):
    agent, chat, _ = make(settings, [PRICING], answer())
    assert run(agent, "   ").reason == "no_text"


def test_long_messages_are_truncated_in_the_private_note(settings):
    agent, chat, _ = make(settings, [PRICING], answer())
    run(agent, "human " + "x" * 1000)
    assert len(chat.sent[1][1]) < 600


BASE_EVENT = {"event": "message_created", "id": 55, "content": "Hi", "message_type": "incoming",
              "private": False, "conversation": {"id": 9, "status": "pending"}}


def test_parse_event_accepts_customer_message_in_bot_conversation():
    m = parse_event(BASE_EVENT)
    assert (m.conversation_id, m.message_id, m.text) == (9, 55, "Hi")


@pytest.mark.parametrize("change", [
    {"event": "conversation_opened"}, {"message_type": "outgoing"}, {"private": True},
    {"conversation": {"id": 9, "status": "open"}}, {"conversation": {}},
])
def test_parse_event_ignores_other_events(change):
    assert parse_event({**BASE_EVENT, **change}) is None


@pytest.mark.parametrize("text", [
    "I think someone hacked my account, there are logins I do not recognize.",
    "There are sign-ins I don't recognize on my account", "Someone else logged into my account last night",
    "My account was compromised", "unauthorized access to our workspace", "a hacker got my password",
    "Acho que minha conta foi hackeada", "Invadiram minha conta!", "Alguém entrou na minha conta",
    "Tem acessos que eu não reconheço", "Vi logins que não fiz", "Minha senha foi vazada",
])
def test_account_compromise_is_detected(text):
    assert reports_compromise(text)


@pytest.mark.parametrize("text", [
    "How do I reset my password?", "Esqueci minha senha", "Is my data safe from hackers?",
    "Why was my new password rejected?", "Como vejo quem acessou um documento?", "How do I turn on 2FA?",
    "Can I see which devices are logged in?", "Como evitar invasão de conta?",
])
def test_ordinary_security_questions_are_not_compromise_reports(text):
    assert not reports_compromise(text)


def test_linear_flow_hands_off_a_reported_compromise_before_retrieval(settings):
    agent, chat, ans = make(settings, [PRICING], answer())
    agent.retrieve = lambda q, k: pytest.fail("no retrieval for a security issue")
    d = run(agent, "Alguém entrou na minha conta e mudou meu e-mail")
    assert (d.action, d.reason) == ("escalate", "security_or_legal") and ans.calls == 0
