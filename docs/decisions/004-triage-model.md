# Decision 004: Model for triage

Date: December 2026. Status: accepted.

## Context

[Lab 3](../lab-03-triage.md) classifies every customer message into six fields to route it. The original plan compared Claude Haiku 5.5 with an OpenAI model. Creating another vendor account and key was not worth it for a lab, so the comparison is between two Claude models: Haiku 5.5 (USD 0.10 / 0.50 per million tokens) and Sonnet 5.5 (USD 2 / 10).

## Decision

Use **`claude-haiku-5-5`** for triage (`TRIAGE_MODEL`).

## Why

On 100 test tickets with the same prompt ([evaluation](../lab-03-evaluation.md)): both models got all six fields right on 88% of tickets. Haiku was better on team (99% against 96%) and category (98% against 93%), which decide routing; Sonnet was better on intent (97% against 91%), which does not. Haiku cost USD 0.016 for the 100 tickets against USD 0.32, and answered in about 0.7 s against 1.4 s. Triage runs on every customer message, so cost and latency matter more than a few points on a field that does not drive routing.

## Consequences

- About USD 0.00016 per message at current prices, small next to the answer call.
- `TRIAGE_MODEL` and the prices are configuration; Sonnet can be switched on without code changes.
- Revisit if real tickets show lower accuracy than the synthetic set, or when a fully reviewed label set exists (only a sample of 40 of 250 labels is reviewed).
