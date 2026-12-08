# Decision 006: Models and flags for the Lab 4 agent

Date: December 2026. Status: accepted. Deployed on 7 December 2026; Sonnet for the check was kept after the Lab 5 measurement ([Decision 007](007-lab5-security-rule-and-check.md)).

## Context

[Lab 4](../lab-04-rag-agent.md) adds a model call to the flow (the groundedness check) next to triage and the answer. The question is which model runs each step, and how the new flow reaches production without risking the one that works.

## Decision

| Step | Model | Why |
|---|---|---|
| Triage | `claude-haiku-5-5` | Runs on every message; [Decision 004](004-triage-model.md) measured it as accurate as Sonnet on the fields that drive routing, at a twentieth of the cost |
| Answer | `claude-haiku-5-5` | Same model as Labs 2 and 3, which passed the evaluation; the answer is checked afterwards |
| Groundedness check | `claude-sonnet-5-5` | This step is the safety net for "never invent a policy", and a check should not be weaker than what it checks |

All three are configuration (`TRIAGE_MODEL`, `ANSWER_MODEL`, `VERIFIER_MODEL`, with prices). The graph flow is off by default (`GRAPH_ENABLED=false`) and traces are off by default (`LANGFUSE_ENABLED=false`), so merging the code changes nothing in production.

## Consequences

- The check adds one Sonnet call to every answer that reaches it: roughly USD 0.0025 at the current prices, against about USD 0.0004 for triage and answer together. Escalations decided before retrieval never reach it.
- The check fails closed. Any error, timeout or doubt becomes a hand-off, which costs staff time but never a wrong answer.
- Whether Sonnet is worth it for the check, or Haiku is enough, is an open question. Langfuse records model, tokens, cost and latency per step, and a labelled set of good and bad drafts would measure it. Until then Sonnet is the safe choice.
- The model ids and prices in this file are the ones used when it was written (checked against the official price list on 7 December 2026); they are configuration and change over time.
