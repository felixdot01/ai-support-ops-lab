# Decision 011: Events in SQLite, SLA alerts from a cron checker

Date: 10 December 2026. Status: proposed with the Lab 9 pull request.

## Context

Lab 9 needs a record of what the support operation did (for a dashboard, a Voice of Customer report and the cost),
and an alert before a first-reply target per plan is missed. The [v2 plan](https://claude.ai/artifact/URzmrsdGMgVRG8CjavL2VS)
lists n8n as optional for the alert. Two choices had real alternatives.

## Where the events live

| Option | For | Against |
|---|---|---|
| **SQLite file written by the agent** (chosen) | Standard library; same pattern as the business API (Lab 6) and the same online backup (Lab 7); the dashboard reads a copy offline | Two writers (agent and checker); not for a high volume |
| A table in the `hefstai_kb` Postgres database | Concurrent writes; already backed up | The agent's role `kb_app` would need write access to a database it only reads today; mixes analytics with retrieval |
| Langfuse traces only | Already there, with tokens and cost | Cloud service, sampling and retention limits; not queryable offline; SLA alerts are not traces |
| Chatwoot's own reports | Human reply times, no code | No triage enums, no AI decisions, no cost; Chatwoot's database holds customer text, which the analytics must not read |

## How the SLA alert runs

| Option | For | Against |
|---|---|---|
| **Python checker in the agent image, from cron** (chosen) | Pure SLA functions with tests (time zones, support hours); reuses the Chatwoot client with retries; nothing new to run, patch or back up | Cron granularity (10 minutes); one more cron line |
| n8n workflow | Visual, easy to change alerts; the v1 plan had it | A new service, database and login to harden and back up on a 8 GB VPS; support-hour arithmetic would still be code inside it; Lab 3 already chose to keep automation in the agent |
| Chatwoot SLA policies | Built into the helpdesk | Not in the community edition this lab runs |
| A loop inside the agent's web process | No cron | Couples alerts to the webhook process and its restarts; the agent bot token would need more scope |

## Decision

SQLite for the events, with an allowlist of columns and no text, and a cron checker in the agent image. n8n stays
out, as in Lab 3. The checker uses a separate Chatwoot token (`SLA_CHATWOOT_TOKEN`) from an agent-role user if the
bot token cannot list conversations; never an administrator token.

## Consequences

- The events file is in the backup set and in the restore check; copies on the maintainer's computer feed the dashboard.
- A busier operation would move the events table to Postgres; the schema is one table and the code has one insert.
- Alerts show inside Chatwoot (label, urgent priority, private note), where people already work. Nothing pages anyone
  outside support hours, which matches the help center's promise.
