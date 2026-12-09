# Lab 2, steps 3 and 4: Support agent and human hand-off

Status: deployed on the VPS behind Cloudflare edge rules and tested from the widget (December 2026). Part of [Lab 2](lab-02-knowledge-base-rag.md).

## Problem

Customers write in the Chatwoot widget. The agent must answer from the help center with a cited source, and hand the conversation to a person, with a summary, whenever it should not answer: billing and other sensitive topics, complaints, explicit requests for a human, and low confidence.

## Decision

- **Chatwoot Agent Bot** on the "Hefstai Lab Support" inbox. New conversations start as *pending* (owned by the bot); handing off sets them to *open* for the human team.
- **Webhook over the public route** `https://support.hefstai.com/hooks/chatwoot`, authenticated with Chatwoot's HMAC signature ([Decision 003](decisions/003-agent-webhook-and-model.md)).
- **One Claude call per message** with `claude-haiku-5-5` and structured output; model id, token cap and effort are configuration.
- Retrieval reuses the Lab 2 index (`hefstai_kb`, top 5 sections).

## Flow

```mermaid
flowchart TD
    W[Chatwoot webhook<br/>message_created] --> S{HMAC signature<br/>and timestamp valid?}
    S -- no --> R401[401, dropped]
    S -- yes --> F{customer message in a<br/>bot-owned conversation?}
    F -- no --> I[204, ignored]
    F -- yes --> Q[queue, 202]
    Q --> H{asks for a human?<br/>rate limit? daily budget?}
    H -- yes --> E[hand off]
    H -- no --> K[retrieve 5 sections]
    K --> C{top similarity >= MIN_SIMILARITY<br/>and top section not sensitive?}
    C -- no --> E
    C -- yes --> L[Claude: answer + signals]
    L --> P{grounded, cites retrieved articles,<br/>no complaint, no human needed,<br/>no sensitive citation?}
    P -- no --> E
    P -- yes --> A[reply with Source line]
    E --> E1[message to customer] --> E2[private note with summary] --> E3[conversation set to open]
```

## Escalation rules

| Reason in logs | Trigger | Claude called? |
|---|---|---|
| `human_requested` | "human", "real person", "talk to someone", "atendente", "falar com alguém"... | no |
| `rate_limited` | more than 10 replies per conversation per hour, or 60 in total | no |
| `daily_budget_reached` | estimated spend for the day (UTC) reached `DAILY_BUDGET_USD` | no |
| `low_confidence` | best section below `MIN_SIMILARITY` | no |
| `sensitive_topic` | best section, or any cited article, is flagged `sensitive` (billing, refunds, 2FA recovery, security, deletion) | before or after |
| `model_needs_human` | Claude says staff action is needed or the customer is upset | yes |
| `complaint` | Claude classifies the message as a complaint | yes |
| `not_grounded` | Claude says the sections do not answer it, gives no answer, or cites an article that was not retrieved | yes |
| `model_<error>` | API error, refusal or truncated output | yes |

The private note for the human agent contains the reason, Claude's one-line summary when there is one, the customer's last message (first 300 characters) and the closest help-center sections.

## Security

| Control | How |
|---|---|
| Webhook authenticity | `X-Chatwoot-Signature` = HMAC-SHA256(bot secret, `timestamp.body`), constant-time compare |
| Replay | timestamp must be within 5 minutes; each message id is handled once |
| Exposure | Caddy forwards only `POST /hooks/chatwoot`, body at most 64 KB; the service listens on `127.0.0.1:8100`; no `/docs` or OpenAPI endpoints |
| Edge filtering | Cloudflare rules: block other methods on the path, rate-limit it (see Deployment) |
| Least privilege | Chatwoot agent-bot token (not an admin token); database role `kb_app` |
| Secrets | only in `agent/.env` (mode 600), entered with `scripts/set-secret.sh` (hidden input, never in argv or history) |
| Prompt injection | customer text is wrapped as data; the model may only use the retrieved sections; output is a fixed schema; citations are checked against what was retrieved |
| Cost | Haiku, `max_tokens` 2048, effort `low`, per-conversation and global rate limits, daily spend cap, plus a monthly limit in the Anthropic Console |
| Container | non-root, read-only filesystem, all Linux capabilities dropped, `no-new-privileges`, 2 GB / 1 CPU / 128 processes |
| Logs | ids, decision, similarity, tokens and cost; never the message text |

## Choosing MIN_SIMILARITY

`python -m hefstai_agent.calibrate` runs retrieval only (no Claude calls, no cost) on the 40 in-scope questions and 20 out-of-scope questions ([`agent/eval/out_of_scope.jsonl`](../agent/eval/out_of_scope.jsonl), weather, football, recipes...) and prints, for thresholds from 0.20 to 0.60, how many in-scope questions keep the right article and how many out-of-scope questions are escalated. Result on the VPS (December 2026, `embeddinggemma-300m`, top 5 sections):

| MIN_SIMILARITY | In-scope kept (of 40) | Out-of-scope escalated (of 20) |
|---|---|---|
| 0.26 | 39 | 17 |
| 0.28 | 39 | 18 |
| 0.30 | 38 | 18 |
| 0.32 | 38 | 19 |
| **0.34** | **38** | **20** |
| 0.38 | 38 | 20 |
| 0.40 | 36 | 20 |
| 0.44 | 35 | 20 |
| 0.50 | 29 | 20 |
| 0.60 | 10 | 20 |

**0.34** is the lowest threshold that escalates every out-of-scope question while keeping 38 of 40 in-scope ones; it is now the default. Values up to 0.38 give the same result, so 0.34 leaves margin on the in-scope side. The two in-scope questions lost at 0.34 are escalated to a person, not answered wrongly.

## Cost estimate

Per answered message: about 1,500 to 3,000 input tokens (instructions + 5 sections) and 100 to 300 output tokens. At USD 0.10 / 0.50 per million tokens that is roughly USD 0.0003 to 0.0005 per answer, so USD 5 covers on the order of 10,000 answers. Hand-offs decided before the model call cost nothing. Real numbers come from the `cost_usd` field in the logs.

Measured: the first live answer used 1,781 input and 293 output tokens (USD 0.000325); the [evaluation](lab-02-evaluation.md) averaged USD 0.00028 per model call over 34 calls. At lab volume the monthly spend stays in cents; the USD 5 Console limit is a safety net, not a forecast.

## Tests

| Test | Result |
|---|---|
| Signature: valid, wrong secret, tampered body, missing or malformed headers, stale and future timestamps | passed |
| Duplicate deliveries, rate limits, daily budget | passed |
| Policy: 7 human-request phrasings (EN/PT), 3 normal questions, language guess | passed |
| Decisions: grounded answer with `Source`/`Fonte`, each escalation reason, Claude not called when not needed | passed |
| Event filter: outgoing, private, human-owned conversation, other events ignored | passed |
| HTTP: signed request accepted, bad/missing/old signature 401, body over 64 KB 413, duplicates 204, no docs endpoints | passed |
| All 44 tests inside the container with read-only filesystem, no capabilities, non-root | passed |
| Caddy route on `caddy:2`: GET 405, 70 KB POST 413, small POST forwarded; full Caddyfile validates | passed |
| `set-secret.sh`: special characters, new variable, mode 600, rejects spaces | passed |

Claude itself is replaced by a fake in the tests, so they cost nothing; answer quality is measured in step 5.

## Deployment on the VPS (each step approved before it ran)

1. In the Anthropic Console, set a monthly spend limit (for example USD 5).
2. Check that the running Chatwoot signs bot webhooks:
   `docker compose exec rails grep -c X-Chatwoot-Signature lib/webhooks/trigger.rb` (from `~/lab/chatwoot`, expect `1` or more).
3. Chatwoot: **Settings > Bots > Add bot**, webhook URL `https://support.hefstai.com/hooks/chatwoot`; then connect it to the inbox (**Inbox settings > Bot configuration**). Copy the access token and the secret straight into `set-secret.sh`.
4. `cd agent && cp .env.example .env && chmod 600 .env`, then `bash scripts/set-secret.sh` for `ANTHROPIC_API_KEY`, `CHATWOOT_BOT_TOKEN`, `CHATWOOT_WEBHOOK_SECRET`.
5. `docker compose build`, `docker compose run --rm agent python -m pytest -q`, `docker compose run --rm agent python -m hefstai_agent.calibrate`, set `MIN_SIMILARITY`.
6. Add [`agent/deploy/Caddyfile.hooks`](../agent/deploy/Caddyfile.hooks) to the Caddyfile, `caddy validate`, reload Caddy.
7. Cloudflare (Security > WAF): a custom rule that blocks `URI Path equals /hooks/chatwoot and Request Method not equals POST`, and a rate-limiting rule on that path (Free plan: 10-second period, for example 20 requests).
8. `docker compose up -d`, then test from the widget: a pricing question, "quero falar com um atendente", a refund question and an off-topic question.

## Live test from the widget

Four messages sent from the Chatwoot widget, each in a new conversation except the second. Values from the agent's log, which holds no message text.

| Message | Decision | Top similarity | Cost (USD) | Checked in Chatwoot |
|---|---|---|---|---|
| "Quais planos vocês têm e quanto custa cada um?" | answered, cites `plans-and-pricing` | 0.434 | 0.000325 (1,781 in / 293 out tokens) | all prices match the article; `Fonte: Plans and pricing` |
| "quero falar com um atendente" (same conversation) | hand-off, `human_requested` | - | 0 (no model call) | conversation Open, unassigned, private note with reason and last message |
| "Can I get a refund for last month?" | hand-off, `sensitive_topic` | 0.614 | 0 | English hand-off message |
| "Qual a previsão do tempo amanhã em São Paulo?" | hand-off, `low_confidence` | 0.107 | 0 | hand-off message |

Problems found and fixed during the test:

- Chatwoot runs with forced HTTPS and answered the agent's loopback calls with a redirect, so the first reply was not delivered. The agent now sends `X-Forwarded-Proto: https` on loopback calls and never follows redirects.
- The weather question got the English hand-off message because language detection relied on a few keywords. It now uses Portuguese-only characters and a count of common words.
- The first answer used European Portuguese terms; the instructions now ask for Brazilian Portuguese.

## Edge rules (Cloudflare)

| Rule | Expression | Action | Check from the VPS |
|---|---|---|---|
| Custom rule "Block non-POST on Chatwoot webhook" | host `support.hefstai.com`, path `/hooks/chatwoot`, method not `POST` | Block | GET returns `403` from Cloudflare (was `405` from Caddy) |
| Rate limiting rule "Rate limit Chatwoot webhook" (the one rule of the Free plan) | host `support.hefstai.com`, path `/hooks/chatwoot` | 20 requests per 10 seconds per IP, then Block for 10 seconds | 60 unsigned POSTs, 20 in parallel: 41 reached the agent (`401`), 19 got `429` |

Cloudflare counts approximately: 25 sequential POSTs right after the rule was created were not blocked, and the burst above let 41 through before blocking. The agent's own limits stay the real cap; the edge rule only cuts floods early. Chatwoot's webhooks come from the VPS address, so a flood from that address would also block real webhooks for 10 seconds. Chatwoot retries a 429 up to 3 attempts, 3 seconds apart; if all fail it moves the conversation to the human queue, so a customer is never left with the bot.

## Limitations

- One instance; the queue, duplicate filter, rate limits and spend counter live in memory and reset on restart. Lab 7 drains the queue on a normal stop and tests what is lost ([restart table](lab-07-reliability.md#restart-what-is-kept-and-what-is-lost)).
- Each message is answered on its own, without the earlier turns of the conversation.
- The spend cap is an estimate from token prices in `.env`; the Console limit is the hard stop.
- Billing questions are always handed off, even harmless ones such as "Do you accept PayPal?".
- The human-request detection is a keyword list (plus Claude's `needs_human`); unusual phrasings may get an answer first.
- Attachments are ignored; a message with no text is handed off.
- A sensitive section at the top of the results hands the message off even when the question itself is harmless (in the evaluation: "How do I cancel my subscription?" was handed off because the refund policy ranked first).
- Portuguese questions score lower against the English articles and are handed off more often.
- The hand-off message promises a reply during support hours, but nobody watches the human queue in this lab.
