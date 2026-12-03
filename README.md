# AI Customer Experience & Support Operations Lab

A 30-day portfolio project: building the support operation of a fictional AI SaaS company on real infrastructure, one lab at a time. Each lab documents the problem, the decision, the steps, the tests, the result and the limitations.

Live domain: `hefstai.com` (helpdesk at `support.hefstai.com`). Languages: English and Portuguese.

## Architecture (Lab 1)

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

## Architecture (Lab 2, in progress)

Solid lines are running; dashed lines are built but not deployed yet (agent service, Lab 2 steps 3 and 4; [details](docs/lab-02-agent.md)).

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
        CW -.->|webhook: new message| AG[Agent service]
        AG -.->|retrieve top-k sections| DB2
        AG -.->|answer with cited source<br/>or hand off to a human with a summary| CW
    end
    AG -.->|HTTPS, API key from .env| LLM[Anthropic API]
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
| DNS / CDN | Cloudflare Free (domain registered at Namecheap) |

## Monthly cost

| Item | Cost |
|---|---|
| VPS (Hostinger KVM 2, monthly billing) | about EUR 11 (R$ 70.99) |
| Domain `hefstai.com` | about EUR 1 per month (annual fee spread out, approximate) |
| Cloudflare Free | EUR 0 |
| Chatwoot (self-hosted community edition) | EUR 0 |
| Embeddings (local model, Lab 2) | EUR 0 |
| LLM API (Claude Haiku 5.5, Lab 2) | estimated under USD 1 at lab volume; daily cap USD 0.50 and a monthly Console limit |
| **Target total** | **EUR 10 to 15** |

## Lab status

- [x] **Lab 1: Infrastructure and helpdesk** ([docs](docs/lab-01-infrastructure.md))
- [ ] **Lab 2: Knowledge base, RAG and AI agent answering in Chatwoot** ([docs](docs/lab-02-knowledge-base-rag.md)): knowledge base and retrieval running; agent built, deployment next
- [ ] Later labs: automation, observability, evaluation, model comparison
- [ ] Portfolio packaging

Open items in Lab 1: automated backups and an offsite backup copy.

## Documentation

- [Lab 1: Infrastructure](docs/lab-01-infrastructure.md)
- [Lab 2: Knowledge base, RAG and AI agent](docs/lab-02-knowledge-base-rag.md)
- [Lab 2: Support agent and human hand-off](docs/lab-02-agent.md)
- [Runbook](docs/runbook.md)
- [Decision 001: VPS provider](docs/decisions/001-vps-provider.md)
- [Decision 002: Local embeddings and pgvector](docs/decisions/002-local-embeddings.md)
- [Decision 003: Agent webhook route and answer model](docs/decisions/003-agent-webhook-and-model.md)
- [Security and publishing hygiene](SECURITY.md)

## Security

No secrets, IP addresses or personal data are published here. The server IP appears as `<VPS_IP>`, and all secrets are placeholders (see [`.env.example`](.env.example)). The safe way to generate and store secrets, and a pre-publish checklist, are in [SECURITY.md](SECURITY.md).
