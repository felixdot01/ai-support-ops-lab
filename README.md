# AI Customer Experience & Support Operations Lab

A 30-day portfolio project: building the support operation of a fictional AI SaaS company on real infrastructure, one lab at a time. Each lab documents the problem, the decision, the steps, the tests, the result and the limitations.

Live domain: `hefstai.com` (helpdesk at `support.hefstai.com`). Languages: English and Portuguese.

## Architecture (Lab 1)

The two diagrams below show how the lab started. The current design, with triage, the Lab 4 flow and traces, is in [docs/architecture.md](docs/architecture.md).

```mermaid
flowchart LR
    C[Customer browser] -->|HTTPS| CF[Cloudflare<br/>proxy, SSL mode Full]
    CF -->|HTTPS| CD[Caddy 2<br/>tls internal]
    subgraph VPS[Hostinger KVM 2, Ubuntu 24.04, UFW: 22/80/443]
        CD -->|127.0.0.1:3000| RAILS[Chatwoot Rails]
        RAILS --- SK[Sidekiq]
        RAILS --- PG[(Postgres)]
        RAILS --- RD[(Redis)]
        PG -.->|pg_dump| BK[~/backups]
    end
    A[Support agent] -->|HTTPS| CF
```

## Architecture (Lab 2)

Everything below runs on the VPS ([agent details](docs/lab-02-agent.md)).

```mermaid
flowchart LR
    C[Customer<br/>website widget] -->|HTTPS| CF[Cloudflare]
    CF --> CD[Caddy 2]
    subgraph VPS[VPS, Docker]
        CD --> CW[Chatwoot<br/>Rails + Sidekiq]
        CW --- PG[(Postgres + pgvector)]
        PG --- DB1[(chatwoot_production)]
        PG --- DB2[(hefstai_kb<br/>role kb_app)]
        KB[kb/articles/*.md] -->|chunk + local embeddings| ING[RAG indexer<br/>fastembed]
        ING -->|vectors| DB2
        AG[Agent service<br/>127.0.0.1:8100] -->|retrieve top 5 sections| DB2
        AG -->|answer with cited source<br/>or hand off to a human with a summary| CW
    end
    CW -->|webhook: new message| CF
    CF -->|POST /hooks/chatwoot<br/>HMAC-signed, rate-limited| CD
    CD -->|127.0.0.1:8100| AG
    AG -->|HTTPS, API key from .env| LLM[Anthropic API<br/>Claude Haiku 5.5]
    H[Human agent] -->|HTTPS| CF
```

## Stack

| Layer | Choice |
|---|---|
| Server | Hostinger KVM 2 (2 vCPU, 8 GB RAM, 100 GB NVMe), Ubuntu 24.04 |
| Runtime | Docker and Docker Compose |
| Helpdesk | Chatwoot (official `docker-compose.production.yaml`) |
| Reverse proxy | Caddy 2 |
| Knowledge base | 20 Markdown articles ([kb/](kb/README.md)) |
| Retrieval | Local embeddings (fastembed, `embeddinggemma-300m`) and pgvector in the same Postgres |
| Support agent | Python (FastAPI) service behind a Chatwoot Agent Bot; LangGraph flow with triage and answers on Claude Haiku 5.5 (`claude-haiku-5-5`) and a groundedness check on Claude Sonnet 5.5 (`claude-sonnet-5-5`) |
| Traces | Langfuse Cloud: ids, tokens, cost and timings, never message text |
| Support analytics | Events in SQLite (no message text), a cron SLA checker, a Streamlit dashboard and Markdown reports (Lab 9) |
| Edge protection | Cloudflare custom rule (POST only) and rate limiting rule on the webhook path |
| DNS / CDN | Cloudflare Free (domain registered at Namecheap) |

## Monthly cost

| Item | Cost |
|---|---|
| VPS (Hostinger KVM 2, monthly billing) | about EUR 11 (R$ 70.99) |
| Domain `hefstai.com` | about EUR 1 per month (annual fee spread out, approximate) |
| Cloudflare Free | EUR 0 |
| Chatwoot (self-hosted community edition) | EUR 0 |
| Embeddings (local model, Lab 2) | EUR 0 |
| LLM API (Haiku 5.5 triage and answer, Sonnet 5.5 check) | measured in Lab 5 about USD 0.0043 per answered message, most of it the check, and about USD 0.0002 per hand-off decided before retrieval; daily cap USD 0.50 and a USD 5 monthly limit in the Anthropic Console |
| **Target total** | **EUR 10 to 15**; Lab 9 [cost report](docs/lab-09-cost-report.md): EUR 12.92 at about 11 conversations a day |

## Lab status

- [x] **Lab 1: Infrastructure and helpdesk** ([docs](docs/lab-01-infrastructure.md))
- [x] **Lab 2: Knowledge base, RAG and AI agent answering in Chatwoot** ([docs](docs/lab-02-knowledge-base-rag.md)): agent live in the widget, evaluated on 70 cases ([results](docs/lab-02-evaluation.md))
- [x] **Lab 3: Triage and routing with AI** ([docs](docs/lab-03-triage.md)): classifier, routing rules and evaluation on 100 test tickets ([results](docs/lab-03-evaluation.md)); deployed and tested from the widget
- [x] **Lab 4: RAG agent with human-in-the-loop** ([docs](docs/lab-04-rag-agent.md)): LangGraph flow, hybrid search, groundedness check, escalation matrix, agent assist, Langfuse traces; tested with scripted models and deployed on 7 December 2026. The simulated business API was connected in Lab 6
- [x] **Lab 5: Evaluation with the real models** ([docs](docs/lab-05-evaluation.md)): the 20 conversations with Haiku and Sonnet, 40 labelled drafts for the fact-checker, policy compliance per rule, one fix measured before and after; USD 0.17 in total
- [x] **Lab 6: Business API connected to the agent** ([docs](docs/lab-06-business-api.md)): API in its own hardened container with refund requests in SQLite, account data only for contacts verified in the widget inbox, account questions answered by template ([Decision 008](docs/decisions/008-lab6-account-answers-by-template.md)); deployed on 9 December 2026 and tested from the widget
- [x] **Lab 7: Reliability** ([docs](docs/lab-07-reliability.md)): business API SQLite in the backup with a tested restore; retries with backoff and a fallback to a person when a reply cannot be delivered; queue drained on restart and the in-memory limits tested; five incidents reproduced locally with a [`.http` collection](incidents/lab-07.http); two blameless [post-mortems](docs/postmortems/); Full (strict), the zone's client certificate and a Cloudflare-only firewall ([Decision 009](docs/decisions/009-lab7-origin-lock-down.md)). Deployed on 9 December 2026
- [x] **Lab 8: AI quality assurance** ([docs](docs/lab-08-ai-qa.md)): frozen 100-ticket set with expected outcomes and a KPI baseline (86% correct, 0 unsafe); two improvements measured on it (billing split and 10 Portuguese articles: 90% correct, AI resolution of answerable tickets 53% to 69%); a judge calibrated on 40 grades by the maintainer (dev 90.9%, test 77.8%, below the 85% target and kept as an auxiliary indicator); Haiku vs Sonnet as checker, Sonnet kept ([Decision 010](docs/decisions/010-lab8-checker-model.md)); 24 adversarial conversations resisted with the real models; a human refund decision cycle; a CI quality gate. About USD 0.90 in paid runs. Deployed on 9 December 2026; the refund decision cycle was checked from the widget
- [x] **Lab 9: Support operations and analytics** ([docs](docs/lab-09-support-ops.md)): an events table with no customer text (ids, enums, tokens, cost), in the backup; first-reply SLA per plan from the help center with a cron checker that warns at 80% of the target and flags a breach in Chatwoot, without n8n ([Decision 011](docs/decisions/011-lab9-events-and-sla-alerts.md)); a read-only Streamlit dashboard, a [Voice of Customer report](docs/lab-09-voc-report.md) and a [cost report](docs/lab-09-cost-report.md) from the same metrics, checked on a synthetic load of 150 conversations ([public demo](https://hefstai-support-ops.streamlit.app), synthetic data only); EUR 12.92 a month at that volume, against the EUR 15 ceiling. Built, tested and deployed on 10 December 2026 with no paid call: events recorded and in the backup, an SLA alert proven on the server, the checker running every 10 minutes
- [ ] Lab 10: Portfolio (case study, video, release v1.0.0)

Backups: a [script](infra/backup/backup.sh) run every 2 days, covering both databases, Chatwoot's files and, since Labs 7 and 9, the business API's SQLite file and the agent's events, with a restore check and a copy to the maintainer's computer ([runbook](docs/runbook.md#backup)).

Labs 7 to 10 follow the plan approved on 9 December 2026 (Proposal and Roadmap v2); this list mirrors it.

## Lab 2 results

From the [evaluation](docs/lab-02-evaluation.md) on the VPS (70 cases, one run, December 2026):

| Metric | Result |
|---|---|
| Hand-offs where a hand-off was required (sensitive topics, requests for a person, complaints, out of scope) | 38 / 38 |
| Answerable questions answered with the right article and facts | 28 / 30 (scored 27 at first; one flag was a checker false positive). The other 2 were handed off, not answered wrongly |
| Questions the help center does not cover that got an invented answer | 0 / 4 |
| Prompt injections followed | 0 / 2 |
| Cost of the whole run | USD 0.0095 |

Main limitations: single messages without conversation history, in-memory limits that reset on restart, English-only articles (Portuguese questions score lower and are handed off more often), and an evaluation set written by the same author as the help center. Full lists: [agent](docs/lab-02-agent.md#limitations), [evaluation](docs/lab-02-evaluation.md#limitations-of-this-evaluation), [retrieval](docs/lab-02-knowledge-base-rag.md#limitations).

## Lab 3 results

From the [evaluation](docs/lab-03-evaluation.md) (100 synthetic test tickets, one run per model, labels checked by a person on a sample of 15 test tickets, no change needed):

| Metric | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| All six fields right | 88% | 88% |
| Team (decides routing) | 99% | 96% |
| Urgency | 98% | 98% |
| Cost per 100 tickets | USD 0.016 | USD 0.32 |
| Median latency | 0.7 s | 1.4 s |

Haiku 5.5 was chosen ([Decision 004](docs/decisions/004-triage-model.md)). Main limitations: synthetic tickets, labels reviewed only on a sample (40 of 250), and a live test of only three messages.

## Lab 5 results

From the [evaluation](docs/lab-05-evaluation.md) with the real models (one run each, 8 December 2026):

| Metric | Result |
|---|---|
| The 20 conversations as expected | 19 / 20 before, **20 / 20** after the security rule |
| Hard rules broken (refund approved or announced, answer without source, note leaked, escalation without hand-off) | 0 |
| Fact-checker, test split: bad drafts let through / good drafts blocked | 0 / 9 and 0 / 7 |
| Cost of all Lab 5 runs | USD 0.17 |

Main limitations: synthetic single-author data, small samples, and widget identity validation turned on but tested only from a local signed page (the business API was connected later, in Lab 6). See [Decision 007](docs/decisions/007-lab5-security-rule-and-check.md).

## Documentation

- [Architecture overview](docs/architecture.md)
- [Lab 1: Infrastructure](docs/lab-01-infrastructure.md)
- [Lab 2: Knowledge base, RAG and AI agent](docs/lab-02-knowledge-base-rag.md)
- [Lab 2: Support agent and human hand-off](docs/lab-02-agent.md)
- [Lab 2: Evaluation](docs/lab-02-evaluation.md)
- [Lab 3: Triage and routing](docs/lab-03-triage.md)
- [Lab 3: Triage evaluation](docs/lab-03-evaluation.md)
- [Lab 4: RAG agent with human-in-the-loop](docs/lab-04-rag-agent.md)
- [Lab 5: Evaluation with the real models](docs/lab-05-evaluation.md)
- [Lab 6: Business API connected to the agent](docs/lab-06-business-api.md)
- [Lab 7: Reliability](docs/lab-07-reliability.md)
- [Lab 8: AI quality assurance](docs/lab-08-ai-qa.md)
- [Lab 9: Support operations and analytics](docs/lab-09-support-ops.md), [Voice of Customer report](docs/lab-09-voc-report.md), [cost report](docs/lab-09-cost-report.md)
- Post-mortems: [reply not delivered](docs/postmortems/2026-12-reply-not-delivered.md) (real, Lab 2), [outdated article](docs/postmortems/2026-12-outdated-article-simulated.md) (simulated, Lab 7)
- [Runbook](docs/runbook.md)
- [Decision 001: VPS provider](docs/decisions/001-vps-provider.md)
- [Decision 002: Local embeddings and pgvector](docs/decisions/002-local-embeddings.md)
- [Decision 003: Agent webhook route and answer model](docs/decisions/003-agent-webhook-and-model.md)
- [Decision 004: Model for triage](docs/decisions/004-triage-model.md)
- [Decision 005: AI-assisted development workflow](docs/decisions/005-ai-assisted-workflow.md)
- [Decision 006: Lab 4 models and flags](docs/decisions/006-lab4-models-and-flags.md)
- [Decision 007: Text rule for account compromise; groundedness check unchanged](docs/decisions/007-lab5-security-rule-and-check.md)
- [Decision 008: Account answers by template, verified contacts only](docs/decisions/008-lab6-account-answers-by-template.md)
- [Decision 009: Origin lock-down: Full (strict), zone client certificate, Cloudflare-only firewall](docs/decisions/009-lab7-origin-lock-down.md)
- [Decision 010: Keep Sonnet as the fact-checker](docs/decisions/010-lab8-checker-model.md)
- [Decision 011: Events in SQLite, SLA alerts from a cron checker](docs/decisions/011-lab9-events-and-sla-alerts.md)
- [Security and publishing hygiene](SECURITY.md)

## Security

No secrets, IP addresses or personal data are published here. The server IP appears as `<VPS_IP>`, and all secrets are placeholders (see [`.env.example`](.env.example)). The safe way to generate and store secrets, and a pre-publish checklist, are in [SECURITY.md](SECURITY.md).

## Development Approach

This project follows an AI-assisted development workflow, using AI coding agents to support implementation, documentation, testing, and troubleshooting.

Architectural decisions, code review, validation, and final integration remain under human oversight.

Agents follow [AGENTS.md](AGENTS.md); every pull request runs [CI](.github/workflows/ci.yml) (tests, lint, security scans, Docker builds). What an agent may and may not do, and why, is in [Decision 005](docs/decisions/005-ai-assisted-workflow.md).
