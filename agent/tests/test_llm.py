import asyncio
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from conftest import PRICING

from hefstai_agent.llm import AnswerResult, Answerer


class FakeMessages:
    def __init__(self, exc=None, response=None):
        self.exc, self.response = exc, response

    async def parse(self, **kwargs):
        if self.exc:
            raise self.exc
        return self.response


def answerer(**kw):
    return Answerer("claude-haiku-5-5", 1024, "low", client=SimpleNamespace(messages=FakeMessages(**kw)))


def validation_error():
    try:
        AnswerResult.model_validate({"language": "en"})
    except Exception as e:  # pydantic.ValidationError
        return e


def request_error(cls, status):
    return cls("boom", response=httpx2.Response(status, request=httpx2.Request("POST", "https://api.test")), body=None)


def test_invalid_output_becomes_an_outcome_not_an_exception():
    out = asyncio.run(answerer(exc=validation_error()).answer("How much is Pro?", [PRICING]))
    assert out.result is None and out.error == "invalid_output"


@pytest.mark.parametrize("exc,error", [
    (request_error(anthropic.RateLimitError, 429), "rate_limited"),
    (request_error(anthropic.InternalServerError, 500), "api_status_500"),
])
def test_api_errors_still_become_an_outcome(exc, error):
    out = asyncio.run(answerer(exc=exc).answer("How much is Pro?", [PRICING]))
    assert out.error == error


def test_refusal_or_truncation_still_handled():
    response = SimpleNamespace(parsed_output=None, stop_reason="max_tokens",
                               usage=SimpleNamespace(input_tokens=10, output_tokens=1024))
    out = asyncio.run(answerer(response=response).answer("q", [PRICING]))
    assert out.error == "stop_max_tokens" and out.output_tokens == 1024
