"""Tracing: structure, privacy and failure isolation. The real Langfuse SDK runs with an in-memory exporter,
so nothing is sent anywhere."""
import asyncio
import json
import uuid
from dataclasses import replace

import pytest
from conftest import PRICING, FakeAnswerer, FakeChatwoot, FakeTriager, FakeVerifier, answer, triage_result
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from hefstai_agent.service import IncomingMessage, SupportAgent
from hefstai_agent.tracing import (
    LangfuseTracer, NullTracer, build_tracer, export_only_our_spans, mask_long_strings, node_usage, safe_metadata,
)

SECRET_TEXT = "my card 4111 1111 1111 1111 was charged twice, call Ana Souza at ana@example.test"
NODES = {"guard", "triage", "gate", "policy", "account", "retrieve", "answer", "verify", "finalize"}


@pytest.fixture
def exporter():
    return InMemorySpanExporter()


@pytest.fixture
def tracer(exporter):
    # the SDK keeps one client per public key, so each test needs its own key to get its own exporter
    client = Langfuse(public_key=f"pk-test-{uuid.uuid4().hex[:12]}", secret_key="sk-test", base_url="http://127.0.0.1:1",
                      span_exporter=exporter, tracing_enabled=True, flush_at=1, mask=mask_long_strings)
    return LangfuseTracer(client, "test")


def make(settings, tracer, hits=(PRICING,), result=None, verifier=None, triage=None):
    settings = replace(settings, graph_enabled=True, triage_enabled=True)
    chat = FakeChatwoot()
    agent = SupportAgent(settings, lambda q, k: list(hits), FakeAnswerer(result or answer()), chat,
                         FakeTriager(triage or triage_result()), verifier=verifier or FakeVerifier(), tracer=tracer)
    return agent, chat


def run(agent, text="How much is Pro?"):
    return asyncio.run(agent.handle(IncomingMessage(7, 100, text)))


def spans(tracer, exporter):
    tracer.shutdown()
    return {s.name: dict(s.attributes) for s in exporter.get_finished_spans()}


def test_one_trace_per_message_with_a_span_per_node(settings, tracer, exporter):
    agent, _ = make(settings, tracer)
    assert run(agent).action == "answer"
    got = spans(tracer, exporter)
    assert set(got) == NODES | {"support_message"}
    root = got["support_message"]
    assert root["session.id"] == "conversation-7" and root["langfuse.trace.name"] == "support_message"
    assert root["langfuse.observation.metadata.action"] == '"answer"'
    assert float(root["langfuse.observation.metadata.total_cost_usd"]) > 0


def test_model_nodes_are_generations_with_model_usage_and_cost(settings, tracer, exporter):
    agent, _ = make(settings, tracer)
    run(agent)
    got = spans(tracer, exporter)
    for node, model, tin, tout in (("triage", "claude-haiku-5-5", 500, 60), ("answer", "claude-haiku-5-5", 900, 120),
                                   ("verify", "claude-sonnet-5-5", 800, 30)):
        a = got[node]
        assert a["langfuse.observation.type"] == "generation" and a["langfuse.observation.model.name"] == model
        assert json.loads(a["langfuse.observation.usage_details"]) == {"input": tin, "output": tout}
        assert json.loads(a["langfuse.observation.cost_details"])["total"] > 0
    assert got["retrieve"]["langfuse.observation.type"] == "span"
    assert "langfuse.observation.model.name" not in got["retrieve"]


def test_latency_is_recorded_for_the_model_calls(settings, tracer, exporter):
    agent, _ = make(settings, tracer)
    run(agent)
    got = spans(tracer, exporter)
    assert got["triage"]["langfuse.observation.metadata.model_ms"] == "120"
    assert got["verify"]["langfuse.observation.metadata.model_ms"] == "120"


@pytest.mark.parametrize("kwargs,text", [
    (dict(), SECRET_TEXT),
    (dict(verifier=FakeVerifier("unsupported", ["claims about card 4111 and Ana Souza"])), SECRET_TEXT),
    (dict(result=answer(is_complaint=True, handoff_summary="Ana Souza is upset about 4111")), SECRET_TEXT),
    (dict(triage=triage_result(category="refund", intent="action_request")), SECRET_TEXT),
])
def test_no_customer_text_model_output_or_personal_data_in_any_span(settings, tracer, exporter, kwargs, text):
    agent, _ = make(settings, tracer, **kwargs)
    run(agent, text)
    tracer.shutdown()
    everything = json.dumps([dict(s.attributes) for s in exporter.get_finished_spans()], default=str)
    for forbidden in ("4111", "Ana", "ana@example", "charged twice", "The Pro plan costs", "EUR 19", "upset", "claims about"):
        assert forbidden not in everything, forbidden
    assert "langfuse.observation.input" not in everything and "langfuse.observation.output" not in everything


def test_escalation_reason_and_groundedness_are_visible(settings, tracer, exporter):
    agent, _ = make(settings, tracer, verifier=FakeVerifier("unsupported", ["x"]))
    run(agent)
    got = spans(tracer, exporter)
    root = got["support_message"]
    assert root["langfuse.observation.metadata.reason"] == '"not_verified"'
    assert root["langfuse.observation.metadata.groundedness"] == '"unsupported"'
    assert got["verify"]["langfuse.observation.metadata.groundedness"] == '"unsupported"'
    assert "finalize" not in got  # the run stopped at verify


def test_tracing_off_by_default_and_cheap(settings):
    agent = SupportAgent(replace(settings, graph_enabled=True), lambda q, k: [PRICING], FakeAnswerer(answer()),
                         FakeChatwoot(), verifier=FakeVerifier())
    assert isinstance(agent.tracer, NullTracer) and run(agent).action == "answer"


class BrokenClient:
    def create_trace_id(self, **kw):
        raise RuntimeError("down")

    def start_as_current_observation(self, **kw):
        raise RuntimeError("down")

    def flush(self):
        raise RuntimeError("down")


def test_a_broken_tracing_backend_never_breaks_the_customer_flow(settings):
    tracer = LangfuseTracer(BrokenClient(), "test")
    agent, chat = make(settings, tracer)
    assert run(agent).action == "answer" and chat.sent
    tracer.shutdown()


def test_failing_observation_updates_are_swallowed(settings):
    class Obs:
        def update(self, **kw):
            raise RuntimeError("boom")

    class Client(BrokenClient):
        def create_trace_id(self, **kw):
            return "t"

        def start_as_current_observation(self, **kw):
            import contextlib
            return contextlib.nullcontext(Obs())

    agent, _ = make(settings, LangfuseTracer(Client(), "test"))
    assert run(agent).action == "answer"


def test_mask_redacts_long_strings_recursively():
    out = mask_long_strings({"a": "short", "b": ["x" * 65, {"c": "y" * 200}], "n": 5})
    assert out == {"a": "short", "b": ["[redacted]", {"c": "[redacted]"}], "n": 5}


def test_safe_metadata_is_an_allowlist():
    info = {"reason": "not_verified", "top_similarity": 0.5, "text": SECRET_TEXT, "note": "x", "cited": ["a-b"],
            "triage": {"team": "billing", "urgency": "low"}, "assist": {"customer": True, "draft": False},
            "refund_request": "ref_0001", "reason_long": "x" * 100, "triage_error": "x" * 100}
    meta = safe_metadata(info)
    assert meta == {"reason": "not_verified", "top_similarity": 0.5, "cited": ["a-b"],
                    "assist": {"customer": True, "draft": False}, "triage": {"team": "billing", "urgency": "low"}}


def test_node_usage_for_nodes_without_a_model_call():
    assert node_usage("retrieve", {}) == (None, None, None)
    assert node_usage("triage", {}) == (None, None, None)
    assert node_usage("answer", {"input_tokens": 10, "output_tokens": 2, "cost_usd": 0.1}) == (
        {"input": 10, "output": 2}, {"total": 0.1}, None)


def test_build_tracer_wiring(settings, monkeypatch):
    assert isinstance(build_tracer(settings, {}), NullTracer)
    on = replace(settings, langfuse_enabled=True)
    with pytest.raises(SystemExit, match="LANGFUSE_PUBLIC_KEY"):
        build_tracer(on, {"LANGFUSE_SECRET_KEY": "sk-test"})
    with pytest.raises(SystemExit, match="LANGFUSE_SECRET_KEY"):
        build_tracer(on, {"LANGFUSE_PUBLIC_KEY": "pk-test"})
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:1")
    t = build_tracer(on, {"LANGFUSE_PUBLIC_KEY": "pk-test", "LANGFUSE_SECRET_KEY": "sk-test"})
    assert isinstance(t, LangfuseTracer)
    t.client.shutdown()


def test_spans_from_other_libraries_are_not_exported():
    """The Anthropic SDK emits its own span per call; exporting it would double the cost in the dashboards."""
    from types import SimpleNamespace as NS
    assert export_only_our_spans(NS(instrumentation_scope=NS(name="langfuse-sdk")))
    assert not export_only_our_spans(NS(instrumentation_scope=NS(name="anthropic")))
    assert not export_only_our_spans(NS(instrumentation_scope=None))
