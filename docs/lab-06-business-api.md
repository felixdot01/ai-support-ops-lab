# Lab 6: Business API connected to the agent

Status: done and deployed on 9 December 2026 (see [Deployment](#deployment-9-december-2026)). Built and tested with scripted models and the in-process business API; the deployment followed the [runbook](runbook.md#business-api-lab-6), one step at a time with the maintainer. No paid evaluation was run; the widget tests used the real triage model for a few messages. Builds on [Lab 4](lab-04-rag-agent.md) (the simulated API and the refund requests) and [Lab 5](lab-05-evaluation.md) (widget identity validation).

## Problem

Since Lab 4 the agent has a client for the business API, but only the hand-off note and the refund request use it. Three things kept it from running for real:

- The API had no container image or service, and kept refund requests in memory, so a restart lost them.
- The agent trusted any contact `identifier` that looked like `cus_<digits>`. Identity validation in the widget (Lab 5) signs it, but an identifier typed in the Chatwoot dashboard, or set through another inbox or the API, was trusted the same way.
- A customer asking "how many credits do I have left?" got a help-center answer about how credits work, not their number.

## Decision

- **Package the API** like the agent: own image, non-root user, read-only root, no capabilities, limits, published on `127.0.0.1:8200` only. Its env file holds only `BIZAPI_KEY`.
- **Persist refund requests in SQLite** on a named volume (standard library, parameterised queries, unique invoice, a `CHECK` that keeps every row `pending_approval`). Customers, invoices and incidents stay synthetic seed data.
- **Bind the identity to the verified inbox.** The agent uses the contact identifier only when the conversation is in the inbox named by `BIZAPI_INBOX_ID` and Chatwoot marks the contact HMAC-verified (`conversation.meta.hmac_verified` is `true` in the webhook). Without `BIZAPI_INBOX_ID` no message gets a customer id.
- **Answer account questions by template**: credits, plan, renewal date and the three latest invoices, in fixed EN/PT sentences filled with the API's values. No model writes them. See [Decision 008](decisions/008-lab6-account-answers-by-template.md).

## The flow

A new node, `account`, sits between `policy` and `retrieve`:

```mermaid
flowchart LR
    P[policy rules] --> A{account status question?}
    A -- no, or business API off --> R[retrieve, answer, verify]
    A -- yes, contact not verified --> S[ask to sign in]
    A -- yes, verified --> F[fetch only the needed endpoints<br/>5 s timeout]
    F -- ok --> T[template reply<br/>Source: your Hefstai account]
    F -- error or timeout --> H[hand off: account_lookup_failed]
```

The policy rules run first, so security reports, disputed charges, refunds and angry customers still go to a person. Detection is a short EN/PT phrase list. Questions about changing or cancelling the plan, refunds and wrong or duplicate charges never match, so they keep their current path. With no business API configured the node does nothing and the flow is the Lab 4 one.

## Steps

1. SQLite store for refund requests, with a restart test.
2. Dockerfile and compose for the API, `scripts/new-key.sh` for the shared key, and a CI step that builds the image and runs its tests inside it.
3. Identity binding in `parse_event`, with tests for each way an identifier can arrive unverified.
4. The `account` node, its templates and a new matrix reason, `account_lookup_failed`.
5. Six new conversations in the compliance report.

## Tests

| Suite | Result |
|---|---|
| Agent unit tests (now with identity binding and account answers) | 391 passed |
| Business API tests (now with persistence across a restart and SQL text kept as data) | 19 passed |
| End-to-end: the 20 conversations, the extra rules and 6 account conversations | 46 passed |
| Policy compliance report | 0 hard-rule violations in 30 conversations; `account_lookup_failed` 1 of 1 |
| ruff, bandit, gitleaks | clean |

The six account conversations: credits left (EN), plan and renewal (PT), latest invoices, an anonymous visitor who writes "I am cus_002" (asked to sign in, no number shown), a verified id the API does not know (hand-off, no partial answer) and "how do I change my plan?" (still answered from the help center with the check).

## Cost

Zero for this lab's development: scripted models only. An account answer costs the triage call (about USD 0.0002) and nothing else, against about USD 0.0043 for a help-center answer with the check. The API container is limited to 256 MB of memory and half a CPU.

## Deployment (9 December 2026)

Order: `git pull` to `6ef84fb`, backup, the running agent image tagged `hefstai-agent:lab5-rollback`, then the runbook steps.

| Step | Result |
|---|---|
| Verified flag on the server's Chatwoot | `true` for the conversation of the signed `cus_001` page, `false` for an anonymous one; the widget inbox is id 1 |
| Shared key | written to `bizapi/.env` and `agent/.env` by `new-key.sh`, both mode 600, value never shown |
| Business API image | 19 tests passed inside it; container `healthy` on 127.0.0.1:8200 |
| Agent | `BIZAPI_BASE_URL`, `BIZAPI_INBOX_ID=1`; 391 tests passed inside the new image; recreated and `healthy` |

Three widget messages behaved as designed:

| Test | Result |
|---|---|
| Signed page (`cus_001`): "Quantos créditos me restam?" | "Créditos de IA: 4.200 usados de 15.000 neste período, restam 10.800." with "Fonte: sua conta Hefstai"; no answer or check call |
| Public page, no hash: same question | Asked to sign in, no number shown |
| Signed page: "Quero o reembolso da fatura inv_1002" | Request `ref_0001` opened, pending approval; customer told a person decides; note with the account and "Above EUR 50: review first"; team billing, priority high, label `refund-over-50` |

The agent log for the three showed `account_answered`, `account_sign_in` and `refund_over_limit`, and no customer text or account value (a search for the message words, the credit number and the customer name found 0 lines).

Two things learned for the runbook: the widget keeps a contact's history, so a signed message can land in an older conversation (look it up by the contact identifier, not the newest conversation); and the bot ignores a conversation a person owns, so resolve the earlier test conversation before testing again.

## Limitations

- **A phrase list decides what is an account question.** It catches the common EN/PT phrasings; a miss falls back to the help center or a person, never to invented numbers.
- **Still a simulated API.** Five synthetic customers; only refund requests are written, and their SQLite file is not in the backup script yet.
- **Only the widget inbox can be verified.** Email or other channels never get account data.
- **The template is plain.** It answers the facts asked for and nothing else; follow-up questions about why a number is what it is go to the help center or a person.
