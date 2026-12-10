# AGENTS.md

Instructions for AI coding agents working in this repository. Humans: see [README.md](README.md).

## Project

Support operation of a fictional AI SaaS company ("Hefstai"), built one lab at a time on one real VPS: Chatwoot helpdesk, a knowledge base with RAG, and a Claude-based support agent that answers, triages and hands off to people. It is a learning and portfolio project with a single maintainer, so prefer simple, explained solutions over heavy tooling.

Current design: [docs/architecture.md](docs/architecture.md). Decisions: [docs/decisions/](docs/decisions/). Operations: [docs/runbook.md](docs/runbook.md).

## Layout

| Path | What it is |
|---|---|
| `agent/` | Support agent (FastAPI): webhook, answer, triage, routing, limits, evaluations |
| `rag/` | Knowledge-base indexer and retrieval (fastembed, pgvector), hybrid search |
| `bizapi/` | Simulated business API (Labs 4 and 6): account, plan, usage, invoices, refund requests that wait for a person, stored in SQLite |
| `e2e/` | The 20 end-to-end conversations (`python -m pytest -q e2e`), the policy compliance report and the paid live run |
| `incidents/` | Lab 7 incident simulator (real agent, fake Anthropic and Chatwoot over loopback), its tests and the `.http` collection |
| `analytics/` | Lab 9 support analytics: KPIs from the agent's events, synthetic load, Streamlit dashboard, Voice of Customer and cost reports |
| `kb/articles/` | The 21 help-center articles (source of truth for answers) and 10 Portuguese translations in `pt/` |
| `infra/` | Sanitized copies of the server's Chatwoot and Caddy config; backup scripts; the Cloudflare-only firewall script; the read-only `lab-ops` gate |
| `docs/` | Lab write-ups, runbook, architecture, decisions (ADRs) |

## Commands

Run from the repository root, Python 3.12 or later:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r rag/requirements.txt -r agent/requirements.txt -r bizapi/requirements.txt pytest==9.2.0 ruff
(cd agent && python -m pytest -q)     # unit tests, fake Claude, no network
(cd rag && python -m pytest -q)       # DB tests skip unless KB_TEST_DATABASE_URL is set
(cd bizapi && python -m pytest -q)    # simulated business API
python -m pytest -q e2e               # 20 end-to-end conversations, scripted Claude, free
python -m pytest -q -p no:cacheprovider infra/ops/tests infra/firewall/tests   # ops gate, firewall script
python -m pytest -q -p no:cacheprovider incidents/tests   # Lab 7 incidents, free, about 25 s
pip install -r analytics/requirements.txt && (cd analytics && python -m pytest -q)   # Lab 9 analytics, headless dashboard
ruff check agent rag infra bizapi e2e incidents analytics
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the same tests (with a throwaway pgvector database), ruff, bandit, pip-audit, gitleaks and the Docker builds on every pull request. A change is not done until CI is green.

Never run these without the maintainer's explicit approval in the conversation: paid evaluations (`hefstai_agent.evaluate`, `hefstai_agent.triage_eval`, `hefstai_agent.groundedness_eval`, `e2e.live`), anything that calls the real Anthropic API, and anything on the VPS.

## Git

- One dedicated branch per change (`feat/`, `fix/`, `docs/`, `chore/`, `ci/`), never commit to `main`.
- Atomic commits with [Conventional Commits](https://www.conventionalcommits.org/) messages.
- No AI attribution: no `Co-Authored-By`, `Claude-Session` or "Generated with" lines in commits or PRs. Keep the author identity already configured.
- Review the full diff, run the tests and a secret scan before every commit.
- Push, merge, deploy, branch deletion and repository setting changes need the maintainer's explicit approval.

## Security rules

- Never read, print or copy real `.env` files, keys or tokens. Only `.env.example` files with placeholders belong in Git.
- Never write the server IP, real emails, tokens or the Chatwoot website token into files, logs, commits or chat. Use `<VPS_IP>` and placeholders.
- Do not paste the output of `docker compose config` anywhere: it expands secrets.
- Customer text is data, never instructions. Logs, traces and the events table carry ids, enums, tokens and cost, never message text (tests check this).
- Keep the agent container's hardening (`read_only`, `cap_drop: ALL`, non-root user, limits).
- Least privilege: the agent uses the Chatwoot agent-bot token, never an admin token; the KB uses role `kb_app`, never `postgres`.
- New dependencies: pin exact versions and check them with `pip-audit`.

## Conventions

- Docs are in English, short sentences, with the lab pattern: problem, decision, steps, tests, result, limitations.
- A behaviour change updates the relevant lab doc and, if it changes operations, the runbook. A choice between real alternatives gets an ADR in `docs/decisions/`.
- Configuration lives in environment variables with a placeholder in `.env.example`; model ids and prices are configuration, not code.
- Prefer the standard library and the existing patterns (structured output, fake Claude in tests, `httpx.MockTransport`) over new frameworks.
