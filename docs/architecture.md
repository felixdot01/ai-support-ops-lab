# Architecture

Current design of the lab after Lab 6, with the Lab 7 origin lock-down marked * (applied once its server steps are done). The agent runs the Lab 4 flow described at the end. Each lab doc has the detail; this page is the one place that shows how the parts fit.

## Runtime

```mermaid
flowchart LR
    C[Customer<br/>website widget] -->|HTTPS| CF[Cloudflare<br/>proxy, SSL Full strict*,<br/>webhook rules]
    H[Human agent] -->|HTTPS| CF
    CF --> CD[Caddy 2<br/>Origin CA cert,<br/>zone client cert*]
    subgraph VPS[Hostinger KVM 2, Ubuntu 24.04, Docker, UFW 22, 80/443 from Cloudflare only*]
        CD -->|127.0.0.1:3000| CW[Chatwoot<br/>Rails + Sidekiq]
        CD -->|POST /hooks/chatwoot<br/>127.0.0.1:8100| AG[Support agent<br/>FastAPI]
        CW --- RD[(Redis)]
        CW --- PG1[(chatwoot_production)]
        AG -->|role kb_app, top 5 sections| PG2[(hefstai_kb<br/>pgvector)]
        ING[RAG indexer<br/>run on demand] -->|local embeddings| PG2
        KB[kb/articles] --> ING
        AG -->|agent-bot token<br/>reply, labels, priority, team, hand-off| CW
        subgraph PG[Postgres 16 + pgvector, 127.0.0.1:5432]
            PG1
            PG2
        end
    end
    CW -->|bot webhook, HMAC-signed| CF
    AG -->|triage, answer, check| LLM[Anthropic API<br/>Haiku 5.5, Sonnet 5.5 check]
    AG -->|traces: ids, tokens, cost,<br/>no message text| LF[Langfuse Cloud]
```

## Components

| Component | Where | Listens on | Talks to | Docs |
|---|---|---|---|---|
| Cloudflare | Edge | Public | Caddy | [Lab 1](lab-01-infrastructure.md) |
| Caddy 2 | `~/lab/caddy`, host network | 80, 443 | Chatwoot, agent | [infra](../infra/README.md) |
| Chatwoot (Rails, Sidekiq) | `~/lab/chatwoot` | 127.0.0.1:3000 | Postgres, Redis, agent webhook | [Lab 1](lab-01-infrastructure.md) |
| Postgres 16 + pgvector | Chatwoot compose project | 127.0.0.1:5432 | | [Decision 002](decisions/002-local-embeddings.md) |
| Redis | Chatwoot compose project | 127.0.0.1:6379 | | [Lab 1](lab-01-infrastructure.md) |
| RAG indexer | `rag/`, run with `docker compose run` | | `hefstai_kb` | [Lab 2 RAG](lab-02-knowledge-base-rag.md) |
| Support agent | `agent/`, hardened container, host network | 127.0.0.1:8100 | `hefstai_kb`, Chatwoot API, Anthropic API, Langfuse Cloud, business API | [Lab 2 agent](lab-02-agent.md), [Lab 3](lab-03-triage.md), [Lab 4](lab-04-rag-agent.md), [Lab 6](lab-06-business-api.md) |
| Business API (simulated) | `bizapi/`, hardened container, since 9 December 2026 | 127.0.0.1:8200 | SQLite volume `bizapi_data` (refund requests) | [Lab 6](lab-06-business-api.md) |

## Trust boundaries

- **Public surface**: the Chatwoot web app and one webhook path, `POST /hooks/chatwoot`, checked by Cloudflare rules, Caddy (POST only, 64 KB) and the agent (HMAC signature and timestamp window).
- **Loopback only**: Postgres, Redis, Rails and the agent never listen on a public interface.
- **Credentials**: each service has its own `.env` (mode 600) on the server. The agent has the agent-bot token, not an admin token, and the KB role `kb_app`, not `postgres`.
- **Cost**: a daily budget in the agent and a monthly limit in the Anthropic Console.

## Development and delivery

How code gets from a change to the server, and what an AI agent may do at each step: [Decision 005](decisions/005-ai-assisted-workflow.md).

1. Work on a dedicated branch; agents follow [AGENTS.md](../AGENTS.md).
2. A pull request runs CI: tests (with a throwaway pgvector database), ruff, bandit, pip-audit, gitleaks, Docker builds.
3. The maintainer reviews and merges.
4. Deployment is manual on the VPS, following the [runbook](runbook.md).

## Lab 4 flow

Off by default in the code and switched on in the server's `agent/.env` since 7 December 2026. With `GRAPH_ENABLED=true` the agent replaces its linear decision with a LangGraph flow: guard, triage, gate, policy, hybrid retrieval, answer, a groundedness check by a second model, and a hand-off with a richer private note. A simulated business API (`bizapi/`, connected since Lab 6) supplies account facts and opens refund requests that always wait for a person. Traces go to Langfuse Cloud with ids, enums, tokens, cost and timings only. Since Lab 5, a reported account compromise is handed off on its text alone ([Decision 007](decisions/007-lab5-security-rule-and-check.md)), and the widget requires a signed identity before a contact gets an identifier. [Lab 6](lab-06-business-api.md) packages the business API, gives account data only to contacts Chatwoot verified in the widget inbox, and answers account questions by template. Details, the graph diagram and the escalation matrix: [Lab 4](lab-04-rag-agent.md); models and flags: [Decision 006](decisions/006-lab4-models-and-flags.md). [Lab 8](lab-08-ai-qa.md) adds a person's decision on refund requests (a staff route on the business API, never reachable by the agent), Portuguese translations indexed next to the English articles, a quality gate in CI and a frozen 100-ticket set for paid before/after runs; Sonnet stays the checker ([Decision 010](decisions/010-lab8-checker-model.md)).

## Lab 9 operations

Since [Lab 9](lab-09-support-ops.md) the agent writes one row per handled message to an SQLite events table (volume `agent_events`): ids, triage enums, plan, hand-off flags, cited article ids, tokens, cost and timing, never text. A cron checker in the agent image reads the open conversations from Chatwoot and, per the plan's first-reply target, adds `sla-warning` at 80% and `sla-breached` past it, with urgent priority and a private note. The `analytics/` package turns a copy of the events into a Streamlit dashboard, a Voice of Customer report and a cost report, on the maintainer's computer; nothing new is exposed through Caddy ([Decision 011](decisions/011-lab9-events-and-sla-alerts.md)).
