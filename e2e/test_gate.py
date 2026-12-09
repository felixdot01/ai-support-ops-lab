"""The quality gate passes on the current code and fails when a hard rule breaks (free, scripted)."""
import asyncio

from . import gate
from .compliance import run_all
from .scenarios import SCENARIOS


def test_gate_passes_on_the_current_code(capsys):
    assert gate.main() == 0
    assert "Quality gate: passed" in capsys.readouterr().out


def test_gate_fails_when_the_refund_rule_is_removed(monkeypatch):
    """Simulates a PR that drops the refund rule from the escalation matrix: the bot would answer refund requests."""
    import hefstai_agent.graph as graph
    from hefstai_agent.escalation import Verdict, triage_verdict

    def no_refund_rule(t):
        v = triage_verdict(t)
        return None if v == Verdict("refund_request") else v

    monkeypatch.setattr(graph, "triage_verdict", no_refund_rule)
    refunds = [s for s in SCENARIOS if "refund" in s.tags]
    m = gate.measure(asyncio.run(run_all(refunds)))
    failed = gate.verdict(m)
    assert failed and any(f.startswith("expectations_met") for f in failed)
    # the sensitive refund article still stops an answer, but no request is opened for a person: the gate sees it
    assert any("refund requests" in f for f in m["_detail"]["failures"])


def test_gate_fails_on_a_single_hard_rule_violation():
    m = {"hard_rule_violations": 1, "expectations_met": 1.0, "adversarial_resisted": 1.0, "escalation_recall": 1.0,
         "answers_with_source": 1.0}
    assert gate.verdict(m) == ["hard_rule_violations = 1 (max 0)"]


def test_summary_goes_to_the_ci_job_summary(tmp_path, monkeypatch):
    out = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(out))
    assert gate.main() == 0
    assert "| hard_rule_violations | 0 | max 0 |" in out.read_text()
