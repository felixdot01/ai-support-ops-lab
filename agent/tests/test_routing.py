import itertools

import pytest

from hefstai_agent.routing import plan_routing, sla_at_risk
from hefstai_agent.triage import Triage

TEAMS = {"billing": 11, "technical": 12, "account": 13}


def triage(**overrides):
    base = dict(language="pt", intent="problem_report", category="bug_error", urgency="medium",
                sentiment="neutral", team="technical")
    base.update(overrides)
    return Triage(**base)


def test_labels_are_prefixed_sorted_and_unique():
    plan = plan_routing(triage(), TEAMS)
    assert plan.labels == ["cat-bug-error", "int-problem-report", "lang-pt", "team-technical", "urg-medium"]
    assert plan.labels == sorted(set(plan.labels))


def test_team_is_mapped_to_its_id():
    assert plan_routing(triage(team="billing"), TEAMS).team_id == 11
    assert plan_routing(triage(team="account"), TEAMS).team_id == 13


def test_team_without_configured_id_is_not_assigned():
    assert plan_routing(triage(team="billing"), {"technical": 12}).team_id is None
    assert plan_routing(triage(), {}).team_id is None


@pytest.mark.parametrize("urgency,sentiment,intent,risk", [
    ("high", "neutral", "question", True),
    ("high", "positive", "feedback", True),
    ("medium", "negative", "complaint", True),
    ("low", "negative", "complaint", True),
    ("medium", "negative", "problem_report", False),
    ("medium", "neutral", "complaint", False),
    ("low", "neutral", "question", False),
    ("medium", "positive", "feedback", False),
])
def test_sla_risk_rule(urgency, sentiment, intent, risk):
    t = triage(urgency=urgency, sentiment=sentiment, intent=intent)
    assert sla_at_risk(t) is risk
    assert plan_routing(t, TEAMS).sla_risk is risk


def test_sla_risk_raises_priority_and_adds_note():
    plan = plan_routing(triage(urgency="medium", sentiment="negative", intent="complaint"), TEAMS)
    assert plan.priority == "high"
    assert "SLA at risk" in plan.note
    assert "SLA at risk" not in plan_routing(triage(), TEAMS).note


@pytest.mark.parametrize("urgency,priority", [("low", "low"), ("medium", "medium"), ("high", "high")])
def test_priority_follows_urgency_without_risk(urgency, priority):
    t = triage(urgency=urgency, intent="question", sentiment="neutral")
    assert plan_routing(t, TEAMS).priority == priority


def test_note_has_only_enum_values():
    allowed = set("abcdefghijklmnopqrstuvwxyz ,.:\n")
    for urgency, intent in itertools.product(("low", "medium", "high"), ("question", "complaint", "action_request")):
        note = plan_routing(triage(urgency=urgency, intent=intent, sentiment="negative"), TEAMS).note
        assert set(note.lower()) <= allowed
