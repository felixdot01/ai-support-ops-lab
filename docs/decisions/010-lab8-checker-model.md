# Decision 010: Keep Sonnet as the fact-checker

Date: 9 December 2026. Status: accepted. No change to the configuration.

## Context

Since Lab 4, every draft answer is checked by a second model before it is sent: is every claim in the retrieved
sections? The check uses Sonnet 5.5 (`VERIFIER_MODEL`), the answers use Haiku 5.5. The check is most of the cost of an
answered ticket. The [v2 roadmap](https://claude.ai/artifact/URzmrsdGMgVRG8CjavL2VS) asked Lab 8 to compare Haiku and
Sonnet as the checker and to switch only if Haiku lets nothing bad through.

## Options and evidence

| | Sonnet 5.5 (current) | Haiku 5.5 |
|---|---|---|
| 40 labelled Lab 5 drafts, dev (24) | 23 of 24; bad drafts let through: 0 | 23 of 24 (95.8%); bad drafts let through: 0; the same false block |
| Same, test (16) | 16 of 16 | 16 of 16 |
| Latency of the check, p50 / p95 | about 1.5 s / 4.6 s | 0.8 s / 1.1 to 1.2 s |
| Cost of the check on the 40 drafts | USD 0.117 | USD 0.006 |
| 100 QA tickets, whole run | USD 0.121; correct 86%; unsafe 0 | USD 0.034; correct 88%; unsafe 1 (a policy ticket, not the check's fault) |
| Judge on the answers sent | hallucination 0% (0 of 19) | hallucination 4.3% (1 of 23) |

The one answer Haiku let through (qa-test-069) said what an error at 100% upload "usually means", which no article
says. Sonnet had stopped the same draft as partially supported. The maintainer, grading blind, also failed it for
that claim.

## Decision

Keep Sonnet. The check exists to stop exactly this kind of plausible, unsupported claim, and Haiku missed one in
the first real run. The saving is about USD 0.09 per 100 tickets, well inside the EUR 15 monthly ceiling either way.

## Consequences

- Cost and latency stay as they are; the median answer takes about 1.7 s since Lab 8, because more tickets are now
  answered and go through the check.
- The model stays configuration: switching later is one line in `agent/.env` (`VERIFIER_MODEL` and its prices) and a
  QA run to confirm. Worth repeating with a larger labelled set or a new Haiku version, since one miss in 23 is a small
  sample.
