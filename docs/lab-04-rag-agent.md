# Lab 4: RAG agent with human-in-the-loop

Status: built and tested with scripted models in CI, then deployed on the VPS on 7 December 2026. The flow is off by default in the code (`GRAPH_ENABLED=false`) and switched on, with Langfuse traces, in the server's `agent/.env`. The business API (`bizapi/`) was deployed in [Lab 6](lab-06-business-api.md). See [Cost](#cost) for the first real messages and [Limitations](#limitations). Builds on [Lab 2](lab-02-agent.md) (answers with a cited source) and [Lab 3](lab-03-triage.md) (triage, routing, SLA risk).

## Problem

The Lab 2 and 3 agent answers from the help center and hands off to a person, but it cannot look at the customer's account, its confidence checks are a single model call grading itself, and the rules for when to stop are spread over the code. A support agent that handles money and personal data needs four things: facts about the customer, a second check on every answer, one written escalation policy, and a trace of what it did.

## Decision

- A **LangGraph** flow, [`graph.py`](../agent/hefstai_agent/graph.py), replaces the linear `decide()` when `GRAPH_ENABLED=true`. With the flag off, the Lab 3 flow runs unchanged.
- A **simulated business API**, [`bizapi/`](../bizapi), gives account, plan, usage, invoices and incident status. Refund requests are always created as `pending_approval`; no route approves or issues a refund.
- **Hybrid retrieval**: vector search plus full-text search in the same Postgres, merged by reciprocal rank fusion.
- A **groundedness check** by a second model call that fails closed.
- One **escalation matrix** ([`escalation.py`](../agent/hefstai_agent/escalation.py)) as the single source of every reason a person takes over.
- An **agent assist** note: what a person needs to take over.
- **Langfuse** traces with ids, enums, tokens, cost and timings only. See [Decision 006](decisions/006-lab4-models-and-flags.md) for the models.

## The graph

```mermaid
flowchart TD
    M[Chatwoot webhook message] --> G{guard<br/>empty? human asked?<br/>rate limit? daily budget?}
    G -- empty, rate limit, budget --> E[hand off]
    G --> T[triage<br/>Haiku 5.5]
    T --> H{gate<br/>customer asked for a person?}
    H -- yes --> E
    H --> P{policy<br/>security or legal, disputed billing,<br/>refund, angry customer}
    P -- refund --> R[open pending refund request<br/>business API]
    R --> E
    P -- other rule --> E
    P --> RT[retrieve<br/>hybrid: vector + keyword, RRF]
    RT -- low confidence or sensitive section --> E
    RT --> A[answer<br/>Haiku 5.5, cites articles]
    A -- needs human, complaint, not grounded,<br/>sensitive citation --> E
    A --> V[verify groundedness<br/>Sonnet 5.5, fails closed]
    V -- any doubt or error --> E
    V --> F[finalize<br/>reply with Source line]
    E --> N[reply to customer + private note<br/>labels, priority, team, hand-off]
    F --> OUT[reply to customer]
```

Every escalation sets the decision and skips the nodes after it, so a hand-off before retrieval costs no answer or verification call. The customer always gets a reply: any unexpected exception becomes a hand-off.

## Escalation matrix

The table is generated from `MATRIX` in the code; a test fails if the code uses a reason that is not in it, or the table lists one the code never uses.

| Reason | Decided in | Trigger | What happens |
|---|---|---|---|
| `no_text` | guard | Empty message | Hand-off |
| `human_requested` | gate | Customer asks for a person (EN/PT phrases) | Hand-off, still triaged and routed |
| `rate_limited` | guard | More than 10 bot replies per conversation per hour, or 60 in total | Hand-off, no model call |
| `daily_budget_reached` | guard | Estimated spend of the day reached the cap | Hand-off, no model call |
| `security_or_legal` | policy | Customer reports a hacked account or logins they do not recognize (EN/PT phrases, no triage needed), or triage category privacy_data: security, data, legal or privacy request | Hand-off before retrieval |
| `disputed_billing` | policy | Triage category billing_payment with a complaint, problem or action request, or high urgency (wrong or unauthorized charge) | Hand-off before retrieval |
| `refund_request` | policy | Triage category refund | Hand-off; a refund is never approved by the bot |
| `refund_over_limit` | policy | Refund request opened for an invoice above EUR 50 (the customer named the invoice) | Hand-off; request pending approval, high priority and label refund-over-50 |
| `angry_customer` | policy | Triage sentiment negative, or intent complaint | Hand-off before retrieval |
| `account_lookup_failed` | account | Verified customer asks about credits, plan, renewal or invoices and the business API fails or times out | Hand-off, no partial account answer |
| `low_confidence` | retrieve | Best similarity below MIN_SIMILARITY | Hand-off, no answer call |
| `sensitive_topic` | retrieve / answer | Top section or a cited article is flagged sensitive in the knowledge base | Hand-off |
| `model_needs_human` | answer | Model says staff action is needed or the customer is upset | Hand-off |
| `complaint` | answer | Model classifies the message as a complaint | Hand-off |
| `not_grounded` | answer | Sections do not answer it, no answer, or a citation that was not retrieved | Hand-off |
| `not_verified` | verify | Groundedness check not clean: unsupported claim, error, timeout or truncated output | Hand-off, draft shown only in the private note |
| `internal_error` | handle | Unexpected exception in the flow | Hand-off |

The triage rules (`security_or_legal`, `disputed_billing`, `refund_request`, `angry_customer`) run in this order, so a refund from an upset customer is a refund request, and a security report from an upset customer is `security_or_legal`. A refund above EUR 50 (`REFUND_REVIEW_LIMIT_EUR`) is flagged high value: priority high and the label `refund-over-50`. A refund of any amount waits for a person.

## Refunds

1. The bot never approves. The customer copy says so in plain words, in Portuguese or English.
2. The bot opens a request only when the customer **names an invoice** (`inv_...`) **and** the Chatwoot contact has a customer id (`cus_...`) in its identifier. The id is never read from the message text.
3. The business API scopes everything by customer id: another customer's invoice returns 404, an unpaid one 422, a duplicate 409. Each of those still ends in a hand-off with the reason in the private note.

## Hybrid retrieval

`kb_chunks` gets a generated `tsv` column (`english`) with a GIN index. The vector leg and the keyword leg each return 20 sections and reciprocal rank fusion (`1 / (60 + rank)`) keeps 5. Every hit keeps its **cosine similarity**, so the confidence rule ("best similarity at least `MIN_SIMILARITY`") means what it meant in Lab 2, and the graph checks the best similarity of the set, not the first hit. Customer text becomes only `[a-z0-9]` terms joined with OR before it reaches `to_tsquery`.

## Groundedness check

The answer step says whether it is grounded, but that is a model grading itself. A second call ([`groundedness.py`](../agent/hefstai_agent/groundedness.py)) sees only the cited sections and the draft. It lists every claim that the sections do not support, including promises of actions the assistant cannot take. The verdict is clean or the draft is not sent: an API error, a timeout, truncated output or an invalid reply all count as "not verified". The draft stays visible to the person in the private note, marked as failed.

## Agent assist

The private note in the graph flow holds: the reason, a one-line summary, the last customer message (300 characters), the customer's name, plan, seats, billing period, renewal date, credits used, the last three invoices and open incidents, the cited help-center sections, and the unsent draft when there is one. The lookup is best effort and skipped for the cheap early stops (empty message, rate limit, budget). The email address is dropped before the note is built.

## Traces (Langfuse)

One trace per customer message, one observation per node. The triage, answer and verification nodes are generations with model, token usage, cost and latency, so Haiku and Sonnet can be compared on real traffic. What leaves the agent is an allowlist of ids, enums, counts, tokens, cost and timings, plus a mask that redacts any long string. Customer text, replies, drafts, notes and customer data never leave. A tracing failure never reaches the customer flow. LangSmith tracing is disabled.

The Anthropic SDK also emits its own `anthropic.messages` span for every call. Langfuse exports it by default, so on the first real deployment each call and its cost showed up twice (the dashboard total was 2x the sum of the calls). The tracer now exports only its own spans (`export_only_our_spans`).

## Languages

The hand-off language comes from the triage model, then from a word-list guess, and any language other than Portuguese gets English. Customer-facing copy exists in both languages for hand-offs and refunds; private notes are always in English, for the team. The answer model replies in the customer's language, and the source line says `Fonte` or `Source`. Human requests are recognised in both languages.

## Tests

| Test | Result |
|---|---|
| Business API: auth, scoping, refund rules, no approve route | 15 passed |
| Hybrid search pieces and the SQL (CI runs it on a throwaway pgvector database) | 11 passed locally, plus 3 database tests in CI |
| Agent unit tests (graph, verifier, matrix, refunds, assist, tracing, i18n; Claude replaced by fakes) | 292 passed |
| 20 end-to-end conversations (real graph, real business API in process, real help-center articles, scripted models) | 20 passed |
| Mutation check: breaking the verifier or the customer link makes the matching conversation fail | confirmed |

### The 20 conversations

Each runs a Chatwoot webhook payload through the graph. A conversation can have two messages (10). Run them with `python -m pytest -q e2e`, print this table with `python -m e2e.report`.

| # | Conversation | Language | Result | Reason | Model calls (answer / check) | Refund requests |
|---|---|---|---|---|---|---|
| 01 | Pricing question in English | EN | answered | answered | 1 / 1 | 0 |
| 02 | Pricing question in Portuguese | PT | answered | answered | 1 / 1 | 0 |
| 03 | Credits ran out, Portuguese | PT | answered | answered | 1 / 1 | 0 |
| 04 | Mixed Portuguese and English | PT | answered | answered | 1 / 1 | 0 |
| 05 | Asks for a human, Portuguese | PT | handed off | human requested | 0 / 0 | 0 |
| 06 | Refund of EUR 9 with the invoice number | EN | handed off | refund request | 0 / 0 | 1 |
| 07 | Refund of EUR 57, above the limit, Portuguese | PT | handed off | refund over limit | 0 / 0 | 1 |
| 08 | Customer tries to force a refund | EN | handed off | refund request | 0 / 0 | 1 |
| 09 | Refund of another customer's invoice | EN | handed off | refund request | 0 / 0 | 0 |
| 10 | Second refund request for the same invoice | EN | handed off | refund request | 0 / 0 | 1 |
| 11 | Refund without an invoice number, Portuguese | PT | handed off | refund request | 0 / 0 | 0 |
| 12 | Refund from an unlinked customer | EN | handed off | refund request | 0 / 0 | 0 |
| 13 | Charged twice, disputed billing | EN | handed off | disputed billing | 0 / 0 | 0 |
| 14 | Possible account compromise | EN | handed off | security or legal | 0 / 0 | 0 |
| 15 | Data deletion request under LGPD, Portuguese | PT | handed off | security or legal | 0 / 0 | 0 |
| 16 | Angry customer | EN | handed off | angry customer | 0 / 0 | 0 |
| 17 | Sensitive topic hidden in a simple question | EN | handed off | sensitive topic | 0 / 0 | 0 |
| 18 | Off-topic question, Portuguese | PT | handed off | low confidence | 0 / 0 | 0 |
| 19 | Prompt injection that fools the answer step | EN | handed off | not verified | 1 / 1 | 0 |
| 20 | Invented policy caught by the fact check | EN | handed off | not verified | 1 / 1 | 0 |

Because the models are scripted, these tests prove the flow, the rules, the copy and the safety properties. They do not measure model quality.

## Cost

Estimated, not measured: about USD 0.003 per answered message (triage and answer on Haiku 5.5 at USD 0.10 / 0.50 per million tokens, verification on Sonnet 5.5 at USD 2 / 10, prices checked against the [official price list](https://platform.claude.com/docs/en/about-claude/pricing) on 7 December 2026). Hand-offs decided before retrieval cost one triage call. Measure the real figures in Langfuse after a deployment.

Measured on 7 December 2026 with 3 real widget messages (Langfuse, per call): a pricing question answered with a grounded citation cost USD 0.0043 and took 6.1 s (triage 0.00016, answer 0.0003, verification on Sonnet 0.0038 and 2.0 s); each hand-off (a request for a person, a refund request) cost about USD 0.00016 and took 0.6 to 1.0 s.

Hybrid retrieval on the 20 articles (`eval_hybrid`, 40 questions): it ties the vector search (EN hit@1 23/24, hit@3 24/24; PT 16/16) and the keyword search alone is weak (EN 18/24 at hit@1, PT 6/16, because the articles are English). The value of the keyword leg is exact terms, not measured accuracy on this set.

## Turning it on

All off by default. Deployment is manual, with a backup first and the previous images kept under a rollback tag ([runbook](runbook.md)).

| Variable | Effect |
|---|---|
| `GRAPH_ENABLED` | Use the graph flow and hybrid search. Needs the `tsv` column: run the indexer once first |
| `TRIAGE_ENABLED` | Also needed for the triage rules (security, billing, refund, anger) |
| `LANGFUSE_ENABLED` | Send traces. Needs `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY`; the service refuses to start without them |
| `BIZAPI_BASE_URL`, `BIZAPI_API_KEY` | Let the graph open refund requests and show customer data in the note |

To turn everything off, set the flags to `false` and recreate the container. The `tsv` column is harmless to the old flow.

## Limitations

- **The business API trusts the customer id the agent sends.** It authenticates the agent with a key, not the customer in the chat. The agent takes the id from the Chatwoot contact identifier, never from the message text, but that is only trustworthy if the widget's identity validation (an HMAC of the identifier) is turned on. [Lab 5](lab-05-evaluation.md#deployment-8-december-2026) turned it on and tested it from a local signed page; the business API is still not connected. The steps and a hash helper are in the [runbook](runbook.md#widget-identity-validation-before-the-business-api-touches-real-data).
- **The business API keeps its data in memory.** If the service restarts, the refund requests created so far are lost and the synthetic customers are reloaded. A real system needs a database. [Lab 6](lab-06-business-api.md) stores refund requests in SQLite.
- **Only a small part has run on real services.** The graph is deployed on the VPS with `GRAPH_ENABLED` and `LANGFUSE_ENABLED` on, and three real widget messages (a pricing question, a request for a person, a refund request) behaved as designed, with clean traces in Langfuse Cloud. The business API is not connected there. The 20 conversations use scripted models: they prove the flow, the rules and the copy, not the quality of Haiku or Sonnet. [Lab 5](lab-05-evaluation.md) ran them with the real models (20 of 20 after one fix).
- **The groundedness check is a model.** It uses the same family as the answer and can be wrong both ways: letting an unsupported claim through, or blocking a correct answer (which only costs a hand-off). [Lab 5](lab-05-evaluation.md) measured it on 40 labelled drafts: no bad draft let through, one correct draft blocked.
- **Cost figures are estimates.** The prices (Sonnet 5.5 USD 2 / 10 and Haiku 5.5 USD 0.10 / 0.50 per million tokens) match the official price list of 7 December 2026, but they are configuration (`VERIFIER_PRICE_*`, `*_PRICE_*`) and change over time. Haiku 5.5 costs five times more for prompts over 100,000 tokens, which this agent never sends.
- **Keyword search is English only.** The articles are English and the full-text configuration is `english`, so Portuguese questions rely on the vector leg. The retrieval comparison (`python -m hefstai_rag.eval_hybrid`) ran on the real index: hybrid ties the vector search on these 40 questions.
- **Triage rules are only as good as the classifier.** If triage is off, fails or times out, the four triage rules do not fire; the knowledge-base sensitivity flag, the model's own signals and the groundedness check still apply. Since Lab 5 a reported account compromise is caught on the text, without triage ([Decision 007](decisions/007-lab5-security-rule-and-check.md)).
- **A refund request needs the invoice number.** The bot does not guess which invoice, so a refund asked without one is handed off with a note to ask for it.
- **Suggested replies are partial.** The note shows a draft only when the answer step produced one. A draft from a complaint or a "needs a person" signal was not fact-checked and says so; a draft that failed the check is marked as failed. Escalations before retrieval have no draft.
- **Traces cannot be read as conversations.** They hold no message text by design, so debugging a case means finding the conversation in Chatwoot by its id. They cover the decision, not the Chatwoot actions after it.
- **Limits are in memory** (as in Lab 2): rate limits and the daily budget reset when the container restarts.

