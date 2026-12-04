"""Turn a triage result into Chatwoot actions. Pure functions: no I/O, no customer text."""
from __future__ import annotations

from dataclasses import dataclass, field

from .triage import Triage


@dataclass
class RoutingPlan:
    labels: list[str] = field(default_factory=list)
    priority: str | None = None  # Chatwoot priority: "urgent", "high", "medium", "low"
    team_id: int | None = None
    sla_risk: bool = False
    note: str = ""


PRIORITY = {"high": "high", "medium": "medium", "low": "low"}


def sla_at_risk(t: Triage) -> bool:
    """Deterministic rule (not a model decision): blocked or time-critical customers, or upset complainers."""
    return t.urgency == "high" or (t.intent == "complaint" and t.sentiment == "negative")


def plan_routing(t: Triage, team_ids: dict[str, int]) -> RoutingPlan:
    """team_ids maps a team name ("billing", "technical", "account") to its Chatwoot team id.
    A team with no configured id is simply not assigned."""
    at_risk = sla_at_risk(t)
    labels = sorted({
        f"team-{t.team}", f"cat-{t.category.replace('_', '-')}", f"urg-{t.urgency}",
        f"lang-{t.language}", f"int-{t.intent.replace('_', '-')}",
    })
    return RoutingPlan(
        labels=labels,
        priority="high" if at_risk else PRIORITY[t.urgency],
        team_id=team_ids.get(t.team),
        sla_risk=at_risk,
        note=triage_note(t, at_risk),
    )


def triage_note(t: Triage, at_risk: bool) -> str:
    lines = [
        "Triage: " + ", ".join(f"{name} {getattr(t, name).replace('_', ' ')}" for name in
                               ("team", "category", "intent", "urgency", "sentiment", "language")) + ".",
    ]
    if at_risk:
        lines.append("SLA at risk: answer this conversation first.")
    return "\n".join(lines)
