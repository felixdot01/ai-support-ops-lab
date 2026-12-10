"""The Chatwoot label script must register every label the agent can set. Lives here, not in agent/tests,
because it reads infra/ and the agent's tests also run inside the agent image. Free."""
import re
from typing import get_args

from .support import ROOT

from hefstai_agent.sla import TARGETS  # noqa: E402,I001  (sys.path is set by e2e.support)
from hefstai_agent.sla_check import BREACH_LABEL, WARNING_LABEL  # noqa: E402,I001
from hefstai_agent.triage import Triage  # noqa: E402,I001

SCRIPT = ROOT / "infra" / "chatwoot" / "labels.rb"


def script_labels() -> set[str]:
    text = SCRIPT.read_text()
    return {f"{prefix}-{name}" for prefix, names in re.findall(r'"([a-z]+)" => \["#[0-9a-f]{6}", %w\[([^\]]*)\]\]', text)
            for name in names.split()}


def expected_labels() -> set[str]:
    fields = Triage.model_fields
    prefix = {"team": "team", "category": "cat", "intent": "int", "urgency": "urg", "language": "lang"}
    labels = {f"{p}-{v.replace('_', '-')}" for field, p in prefix.items() for v in get_args(fields[field].annotation)}
    return labels | {f"plan-{p}" for p in TARGETS} | {WARNING_LABEL, BREACH_LABEL, "refund-over-50"}


def test_script_registers_every_label_the_agent_sets():
    assert script_labels() == expected_labels()
    assert len(script_labels()) == 31
