"""Traces for the graph flow (Langfuse). Privacy first: a trace holds ids, enums, counts, tokens, cost and
timings. It never holds the customer's text, the model's reply, the draft, the note or any customer data.

Two layers keep it that way: only an allowlist of fields (SAFE_INFO_KEYS) is ever passed to Langfuse, and the
SDK is configured with a mask that redacts any long string as a second line of defence. A tracing failure
never reaches the customer flow: every call is wrapped and errors are dropped.
"""
from __future__ import annotations

import contextlib
import re

# fields of the per-message info dict that are safe to export (ids, enums, numbers, article ids)
SAFE_INFO_KEYS = (
    "reason", "action", "top_similarity", "sla_risk", "groundedness", "unsupported_claims", "verifier_error",
    "triage_error", "refund_high_value", "refund_error", "cited", "assist", "routing_errors", "sla_handoff",
)
MAX_SAFE_STRING = 64
_ENUM = re.compile(r"^[A-Za-z0-9_.:\-/ >]{0,64}$")

# which graph nodes call a model, and the settings attribute that names the model
MODEL_NODES = {"triage": "triage_model", "answer": "answer_model", "verify": "verifier_model"}
# info keys holding each model node's usage
NODE_USAGE = {
    "triage": ("triage_input_tokens", "triage_output_tokens", "triage_cost_usd", "triage_ms"),
    "answer": ("input_tokens", "output_tokens", "cost_usd", None),
    "verify": ("verifier_input_tokens", "verifier_output_tokens", "verifier_cost_usd", "verifier_ms"),
}


def mask_long_strings(data):
    """Langfuse `mask` function: redact any string longer than MAX_SAFE_STRING, recursively."""
    if isinstance(data, str):
        return data if len(data) <= MAX_SAFE_STRING else "[redacted]"
    if isinstance(data, dict):
        return {k: mask_long_strings(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [mask_long_strings(v) for v in data]
    return data


def safe_metadata(info: dict) -> dict:
    """The allowlisted, primitive-only view of the info dict, plus the triage enums."""
    out = {}
    for key in SAFE_INFO_KEYS:
        value = info.get(key)
        if value is None:
            continue
        if isinstance(value, dict):
            value = {k: v for k, v in value.items() if isinstance(v, (bool, int, float)) or (isinstance(v, str) and _ENUM.match(v))}
        elif isinstance(value, list):
            value = [v for v in value if isinstance(v, str) and _ENUM.match(v)]
        elif isinstance(value, str) and not _ENUM.match(value):
            continue
        out[key] = value
    triage = info.get("triage")
    if isinstance(triage, dict):
        out["triage"] = {k: v for k, v in triage.items() if isinstance(v, str) and _ENUM.match(v)}
    return out


def node_usage(node: str, info: dict) -> tuple[dict | None, dict | None, int | None]:
    """(usage_details, cost_details, ms) for a model node, or Nones when the node made no model call."""
    keys = NODE_USAGE.get(node)
    if not keys:
        return None, None, None
    tin, tout, cost, ms = (info.get(k) if k else None for k in keys)
    if tin is None and tout is None and cost is None:
        return None, None, ms
    usage = {"input": int(tin or 0), "output": int(tout or 0)}
    return usage, ({"total": float(cost)} if cost is not None else None), ms


class _NullHandle:
    def done(self, *args, **kwargs) -> None:
        pass

    finish = done


class NullTracer:
    """Default: no tracing, no dependency on langfuse."""

    @contextlib.contextmanager
    def trace(self, conversation_id: int, message_id: int):
        yield _NullHandle()

    @contextlib.contextmanager
    def node(self, name: str, model: str | None = None):
        yield _NullHandle()

    def shutdown(self) -> None:
        pass


class _Handle:
    def __init__(self, observation, kind: str):
        self.obs, self.kind = observation, kind

    def done(self, node: str, info: dict, model: str | None = None) -> None:
        with contextlib.suppress(Exception):  # tracing must never break the flow
            usage, cost, ms = node_usage(node, info)
            meta = {k: v for k, v in safe_metadata(info).items() if k in NODE_META.get(node, ())}
            if ms is not None:
                meta["model_ms"] = int(ms)
            kwargs = {"metadata": meta}
            if self.kind == "generation":
                kwargs.update(model=model, usage_details=usage, cost_details=cost)
            self.obs.update(**kwargs)

    def finish(self, decision_action: str, info: dict, cost_total: float, ms: int) -> None:
        with contextlib.suppress(Exception):
            self.obs.update(metadata={**safe_metadata(info), "action": decision_action, "flow": "graph",
                                      "total_cost_usd": round(cost_total, 6), "decide_ms": ms})


# metadata fields worth showing on each node's observation
NODE_META = {
    "triage": ("triage", "triage_error"),
    "retrieve": ("top_similarity",),
    "answer": ("reason",),
    "verify": ("groundedness", "unsupported_claims", "verifier_error"),
    "policy": ("reason", "refund_high_value", "refund_error"),
    "gate": ("reason",),
    "guard": ("reason",),
    "finalize": ("cited",),
}


class LangfuseTracer:
    """One trace per customer message, one observation per graph node. Model nodes are generations with
    model, token usage and cost, so cost and latency per model can be compared in the Langfuse UI."""

    def __init__(self, client, environment: str = "production"):
        self.client, self.environment = client, environment
        from langfuse import propagate_attributes  # imported here: the null path never needs langfuse

        self._propagate = propagate_attributes

    @contextlib.contextmanager
    def trace(self, conversation_id: int, message_id: int):
        stack = contextlib.ExitStack()
        handle = _NullHandle()
        with contextlib.suppress(Exception):
            trace_id = self.client.create_trace_id(seed=f"{conversation_id}:{message_id}")
            stack.enter_context(self._propagate(session_id=f"conversation-{conversation_id}", trace_name="support_message",
                                                tags=[self.environment, "lab4-graph"]))
            obs = stack.enter_context(self.client.start_as_current_observation(
                trace_context={"trace_id": trace_id}, name="support_message", as_type="span",
                metadata={"conversation": conversation_id, "message": message_id}))
            handle = _Handle(obs, "span")
        try:
            yield handle
        finally:
            with contextlib.suppress(Exception):
                stack.close()

    @contextlib.contextmanager
    def node(self, name: str, model: str | None = None):
        cm, handle = None, _NullHandle()
        try:
            kind = "generation" if name in MODEL_NODES else "span"
            cm = self.client.start_as_current_observation(name=name, as_type=kind)
            handle = _Handle(cm.__enter__(), kind)
        except Exception:
            cm = None
        try:
            yield handle
        finally:
            if cm is not None:
                with contextlib.suppress(Exception):
                    cm.__exit__(None, None, None)

    def shutdown(self) -> None:
        with contextlib.suppress(Exception):
            self.client.flush()


def export_only_our_spans(span) -> bool:
    """Export only the spans this app creates. The Anthropic SDK also emits its own `anthropic.messages` span for
    every call, and Langfuse exports it by default: the same call and cost would count twice in the dashboards."""
    scope = getattr(span, "instrumentation_scope", None)
    return scope is not None and scope.name == "langfuse-sdk"


def build_tracer(settings, environ) -> NullTracer | LangfuseTracer:
    """Production wiring: a Langfuse tracer when LANGFUSE_ENABLED is true and both keys are set, else no tracing.
    Refuses to start with the flag on and a key missing, so a typo cannot silently turn tracing off."""
    if not settings.langfuse_enabled:
        return NullTracer()
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        if not environ.get(key):
            raise SystemExit(f"LANGFUSE_ENABLED is true but {key} is not set. See agent/.env.example.")
    from langfuse import Langfuse

    client = Langfuse(mask=mask_long_strings, environment=settings.langfuse_environment,
                      should_export_span=export_only_our_spans)
    return LangfuseTracer(client, settings.langfuse_environment)
