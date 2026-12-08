# Decision 007: A text rule for account compromise, and no change to the groundedness check

Date: 8 December 2026. Status: accepted.

## Context

[Lab 5](../lab-05-evaluation.md) ran the agent with the real models. Two questions came out of it.

1. The real triage filed "someone hacked my account, there are logins I do not recognize" under `account_access` with negative sentiment. The matrix only sends `privacy_data` to `security_or_legal`, so the conversation went to a person as an angry customer: still handed off, but with the wrong reason. Options: change the triage prompt so compromise goes to `privacy_data`, add a rule on the message text, or both.
2. The groundedness check let no bad draft through on the dev split and blocked one correct draft. Options: tune its prompt on the dev split, or keep it.

## Decision

1. **Add a text rule** (`reports_compromise`, EN/PT phrases) that hands a reported compromise off as `security_or_legal` before retrieval, in both the graph and the linear flow. Do not change the triage prompt now.
2. **Keep the check prompt and model** (Sonnet 5.5, prompt `5cc742a11417`) and confirm them on the test split.

## Why

1. A security issue should not depend on one classifier that can be off, fail or time out (Lab 4, limitation 9). A text rule is deterministic, free, testable with phrase lists and works without triage, like the existing rule for "talk to a person". Changing the triage prompt would also invalidate the Lab 3 evaluation of every field and need a new paid run on 250 tickets for one category.
2. One false block in 24 drafts, on the safe side and probably a label issue, is not evidence for a change. The test split, never used for tuning, scored 16 of 16 with the same prompt.

## Consequences

- Conversation 14 passes with the real triage (run 3: 20 of 20). The rule also covers the linear flow, which had no security rule before.
- A word list misses rare phrasings; the triage rule and the sensitive security article remain behind it. A security question that is not a report ("is my data safe from hackers?") does not match, by test.
- Triage taxonomy stays ambiguous between `account_access` and `privacy_data` for compromise; revisit if triage is retrained.
- The check stays the most expensive step (about USD 0.004 of the USD 0.0043 per answered message). Measuring Haiku as the checker is the next cheap experiment.
