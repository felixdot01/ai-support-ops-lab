"""The label script for Chatwoot must register every label the agent can set."""
import re
from pathlib import Path
from typing import get_args

from hefstai_agent.sla_check import BREACH_LABEL, WARNING_LABEL
from hefstai_agent.sla import TARGETS
from hefstai_agent.triage import Triage

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "chatwoot" / "labels.rb"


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
