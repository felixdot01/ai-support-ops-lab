# Decision 003: Agent webhook route and answer model

Status: accepted (Lab 2, step 3)

## Context

The agent runs on the same VPS as Chatwoot. Chatwoot delivers agent-bot webhooks through its `SafeFetch` client, which refuses private and loopback addresses unless `SAFE_FETCH_ALLOW_PRIVATE_NETWORK` is enabled. Recent Chatwoot versions sign bot webhooks with an HMAC of the timestamp and body. The AI budget is a few euros per month.

## Options considered

| Option | Outcome |
|---|---|
| Enable `SAFE_FETCH_ALLOW_PRIVATE_NETWORK` and call the agent on the Docker network | Weakens Chatwoot's SSRF protection for every outgoing fetch, on a host where Postgres and Redis listen on the private network |
| **Public route `/hooks/chatwoot` through Cloudflare and Caddy, HMAC-verified** | **Chosen.** One authenticated, POST-only path; SSRF protection stays on |
| Claude Sonnet or Opus for answers | Better reasoning, 20 to 40 times the price; not needed for short answers from 5 retrieved sections |
| **`claude-haiku-5-5`, structured output, effort `low`** | **Chosen.** USD 0.10 / 0.50 per million tokens; model id is configuration, so step 5 can compare models |

## Consequences

- The webhook path is reachable from the internet; it relies on the signature, the timestamp window, Caddy's method and size limits, and Cloudflare rules.
- If the running Chatwoot version does not sign bot webhooks, the agent rejects every call; check before deploying.
- Changing the model is one line in `agent/.env`; step 5 measures whether a larger model is worth it.
