# Lab 9: Support operations and analytics

Status: built and tested on 10 December 2026 with scripted models and a synthetic load, and deployed the same day ([runbook](runbook.md#lab-9-support-operations-and-analytics)). No paid call was made.

## Problem

After Lab 8 the agent answers, triages and hands off well, but nobody can see how the operation is doing:

- The only record of what happened is the agent's JSON log and the Langfuse traces. Neither answers "how many conversations did the AI resolve last week?" or "what do customers contact us about?".
- The help center promises a first human reply per plan (Free 72 hours, Starter 48, Pro 24 business hours, Business 4 business hours), but nothing measures it or warns anyone before a target is missed. Lab 7 listed "no alerting" as a limitation.
- The monthly cost was a target (EUR 10 to 15) and a per-message estimate, not a figure checked against the bills.

The [v2 plan](https://claude.ai/artifact/URzmrsdGMgVRG8CjavL2VS) asked for: a table of events without customer text, an SLA per plan with an alert before the breach (n8n optional), a Streamlit dashboard, a Voice of Customer report and the real cost against the EUR 15 ceiling. Done when: the dashboard runs on a synthetic load of at least 100 conversations, an SLA alert fires in a test, and the report cites the dashboard's numbers.

## Decision

| Area | Decision |
|---|---|
| Events | One SQLite table written by the agent (`EVENTS_DB_PATH`, Docker volume `agent_events`): one row per handled message and one per SLA alert. Columns are an allowlist of ids, triage enums, plan, hand-off flags, cited article ids, tokens, cost and timing; every string must be a short enum. No message text, reply, draft, note, name or email. Why SQLite and not Postgres or Langfuse: [Decision 011](decisions/011-lab9-events-and-sla-alerts.md) |
| Plan | The plan of a verified customer (business API, Lab 6) goes into the event and onto the conversation as a `plan-<name>` label at hand-off. An unverified contact has no plan |
| SLA | Targets from [the help center](../kb/articles/20-contacting-support.md). Free and Starter count clock hours; Pro and Business count support hours, Monday to Friday 08:00 to 18:00 Central European Time, with the EU summer-time rule and no time-zone database |
| Alert | A checker run by cron every 10 minutes, inside the agent image, without n8n ([Decision 011](decisions/011-lab9-events-and-sla-alerts.md)). It reads the open conversations' `waiting_since` and plan label. At 80% of the target: label `sla-warning`, priority urgent, a private note with the due time. Past the target: label `sla-breached`, the same priority and a note. Each alert happens once per conversation and is written as an event. A conversation without a plan label gets the Free target, the most lenient one |
| Analytics | A separate `analytics/` package: `metrics.compute` is the only place where KPIs are calculated, and the dashboard, the Voice of Customer report and the cost report all call it, so they always show the same numbers |
| Dashboard | Streamlit, read-only, on the maintainer's computer against a copy of the events from the backup. It is never exposed through Caddy. A public demo on Streamlit Community Cloud (free) shows the synthetic load only |
| Voice of Customer | Rule-based Markdown, no model call: top contact reasons, help-center gaps, sentiment by topic, EN vs PT, hand-off reasons, most cited articles. No quotes, because no text is stored |
| Cost | Fixed bills, the API spend recorded in the events projected to 30 days, the documented paid evaluation runs, and the Anthropic Console figure when the maintainer passes it |

## Steps

1. [`agent/hefstai_agent/events.py`](../agent/hefstai_agent/events.py): schema, `sanitize` (the allowlist), `EventStore.record` (never raises) and the backup CLI (`dump`, `check`). [`service.py`](../agent/hefstai_agent/service.py) records each handled message after the log line; [`graph.py`](../agent/hefstai_agent/graph.py) keeps the verified customer's plan; `deliver()` adds the `plan-<name>` label at hand-off.
2. [`backup.sh`](../infra/backup/backup.sh) adds `events-<ts>.sqlite3` to each set (SQLite online backup inside the running agent); [`restore-check.sh`](../infra/backup/restore-check.sh) checks it in a throwaway agent container with no network.
3. [`sla.py`](../agent/hefstai_agent/sla.py): targets, Central European Time, support-hour arithmetic, `due`, `status`. [`sla_check.py`](../agent/hefstai_agent/sla_check.py): one pass over the open conversations (`ChatwootClient.open_conversations`), alerts and events.
4. [`analytics/`](../analytics/hefstai_analytics/): `metrics.py`, `synthetic.py` (150 seeded conversations written through the agent's own `EventStore` and SLA rules), `dashboard.py`, `voc.py`, `cost.py`.
5. CI lints, tests, scans (bandit) and audits (pip-audit) the new package; the dashboard is run headless in the tests with Streamlit's own test runner.

### Public demo (Streamlit Community Cloud, free)

Live at **https://hefstai-support-ops.streamlit.app** since 10 December 2026, on synthetic data only.

[`analytics/streamlit_app.py`](../analytics/streamlit_app.py) is the entry point for a public demo. It generates the seeded synthetic load in a temporary folder and draws the same dashboard; it has no secret and never reads a real events file, so the public page can only show synthetic data. To publish (the maintainer's own Streamlit account):

1. Sign in at share.streamlit.io with GitHub and allow access to this repository.
2. Create app: repository `felixdot01/ai-support-ops-lab`, branch `main`, main file `analytics/streamlit_app.py`; under Advanced settings pick Python 3.12 and leave Secrets empty.
3. Deploy. Dependencies come from `analytics/requirements.txt`, next to the entry point. A free app sleeps after a period without visits and wakes on the next one.

### Run it locally (free)

```bash
pip install -r analytics/requirements.txt
cd analytics
PYTHONPATH=../agent:. python -m hefstai_analytics.synthetic /tmp/events-synthetic.sqlite3
streamlit run hefstai_analytics/dashboard.py -- /tmp/events-synthetic.sqlite3
PYTHONPATH=../agent:. python -m hefstai_analytics.voc /tmp/events-synthetic.sqlite3
PYTHONPATH=../agent:. python -m hefstai_analytics.cost /tmp/events-synthetic.sqlite3 --usd-eur 0.86
```

## Tests

| What | How | Result |
|---|---|---|
| No customer text in events | A message with a card number and a password goes through the real agent; the SQLite file (and its WAL) is searched for the text, the reply and the price | Not found |
| Allowlist | Free text in an enum column, an unknown plan, a prompt injection as an article id, an unknown column | Dropped |
| Events never block a reply | Event store on a path that cannot be written | Reply sent, error type logged |
| Plan and label | Verified Pro customer asks for a person / unverified contact | `plan = pro` and `plan-pro` label / no plan, no label |
| Backup | `dump` from a WAL database, `check` on the copy, refusal of a non-SQLite file and of another database | Counts match; refusals exit 1 |
| SLA arithmetic | Summer-time switch both ways; Business from Friday 17:00 is due Monday 11:00; Pro over three days; a Saturday or night message starts at the next opening; summer support hours | All as expected |
| SLA alert fires | Checker on 31 open conversations over two pages with a fake Chatwoot: 29 Business conversations at 87% of 4 business hours, one Free conversation after 80 hours, one not waiting | 29 warnings, 1 breach, urgent priority, private notes only; a second run raises nothing; a failed label is not recorded and is retried next run |
| Chatwoot listing | `open_conversations` against an `httpx.MockTransport` | Right path, query and parsing |
| Metrics | A hand-made set of 4 conversations, every KPI checked by hand | All match |
| Synthetic load | 150 conversations, 14 days, both languages, warnings and breaches present, same seed gives the same metrics; a breach always follows a warning and a hand-off | Pass |
| Reports | VoC and cost reports cite `metrics.compute`'s numbers; the committed copies in `docs/` equal a fresh run; each production scenario's items add up to its total, Langfuse moves to Core and the caps bind where expected | Pass |
| Dashboard | Headless run: no exception, synthetic warning shown, tiles equal the metrics; the public demo entry point runs on synthetic data only; also opened in a browser ([screenshot](images/lab-09-dashboard.png)) | Pass |

Totals: agent 492 tests, analytics 14, end-to-end 84, plus the existing suites; ruff, bandit and pip-audit clean.

## Result

On the synthetic load (seed 9, 150 conversations over 14 days), from the dashboard and the [Voice of Customer report](lab-09-voc-report.md):

| Metric | Value |
|---|---|
| AI resolution (answered, never handed off) | 39.3% |
| Handed to a person | 60.7% |
| SLA compliance, first human reply | 95.6% (4 breaches in 91 hand-offs, after 11 warnings) |
| Bot first response, p50 / p95 | 3.8 s / 8.5 s |
| API cost per conversation | USD 0.0033 |
| Estimated CSAT (a proxy, not a survey) | 81.3% |

These numbers describe the synthetic mix, which is an assumption, not the live operation. What the lab proves is the pipeline: events in, alerts out, the same numbers in the dashboard and both reports.

![Dashboard on the synthetic load](images/lab-09-dashboard.png)

### Cost against the EUR 15 ceiling

From the [cost report](lab-09-cost-report.md): fixed bills EUR 12.00 a month (VPS 11, domain about 1), API at the synthetic volume (about 11 conversations a day) EUR 0.92, **total EUR 12.92**. The ceiling allows about 1,050 conversations a month. The paid evaluation runs of Labs 2 to 8 cost USD 1.46 in all, one-off.

One finding: the Anthropic Console limit of USD 5 a month is the real cap on API spend (the agent's USD 0.50 daily cap alone would allow USD 15), and USD 5 is about EUR 4.30, so the worst possible month is **EUR 16.30, above the ceiling**. This is a lab, not a live service, so the limit stays; a live service would lower it to USD 3 (worst case about EUR 14.60) or raise the ceiling.

**If it ran live.** The report breaks the monthly cost down per item at 10, 100 and 1,000 conversations a day, with the observed mix and the measured unit costs:

| EUR per month | 10 a day | 100 a day | 1,000 a day |
|---|---|---|---|
| Model API (triage, answer, Sonnet check) | 0.86 | 8.57 | 85.72 |
| Langfuse Cloud | 0 (Hobby) | 0 (Hobby) | 45.15 (Core) |
| VPS and domain | 12.00 | 12.00 | 12.00 |
| **Total** | **12.86** | **20.57** | **142.86** |

The Sonnet fact check is about 84% of the total API cost at every volume, so it is the first lever (Decision 010 kept it for safety). From about 100 conversations a day the EUR 15 ceiling no longer holds, and the Console limit must go up; from about 150 a day the agent's USD 0.50 daily cap starts handing every message to a person. Not priced: the people who answer the hand-offs, an offsite backup service and a bigger VPS (the KVM 2 was never load-tested).

## Deployment (10 December 2026)

- **Events.** The rebuilt agent recorded a real message as one row (action, category, language, cost, no text). The backup wrote `events-<ts>.sqlite3` and the restore check read it back.
- **Token.** The agent-bot token got `401` on the conversations list, so the checker uses a dedicated Chatwoot user with the Agent role (`SLA_CHATWOOT_TOKEN`), never an administrator. The server has no SMTP, so the invitation email never arrived; the user was confirmed from the Rails console.
- **Alert.** With `SLA_WARN_AT=0.0001` one run warned 6 open conversations with `errors 0`; the test conversation with `plan-business` got `sla-warning`, urgent priority and a note with its due time (4 business hours). A normal run then reported 17 open, 0 warnings, 0 errors.
- **Schedule.** Cron runs the checker every 10 minutes under `flock`, so a slow run never overlaps the next one.
- **Labels.** Adding a label in the Chatwoot UI dropped the triage labels the agent had set through the API, because they were not registered in Settings → Labels. [`labels.rb`](../infra/chatwoot/labels.rb) now registers all 31 from the Rails runner (runbook).

After deployment, a week of real events from the backup replaces the synthetic volume, with the Console's month-to-date figure passed as `--console-usd`.

## Limitations

- **Synthetic data.** The dashboard and the reports were checked on a generated load whose mix of topics, languages, hand-offs and human reply times is an assumption. Real numbers come after deployment.
- **No human reply times.** The events table knows when the bot answered and when an alert fired, not when a person replied, so SLA compliance is "no breach recorded", not a measured first-reply time. Chatwoot's own reports have that number.
- **Estimated CSAT.** There is no survey; the estimate is a rule over resolution, breaches and sentiment, and is always labelled as one.
- **SLA depends on two Chatwoot fields.** The checker uses `waiting_since` and the conversation labels from the conversations list API, and the token must be allowed to list conversations. Both are checked on the server before the cron job is turned on (runbook). The alert labels stay on the conversation after a person replies, so a second long wait in the same conversation is not alerted again.
- **Holidays.** German public holidays are not modelled; a Pro or Business conversation on a holiday gets warned too early.
- **Unverified contacts get the Free target.** Most widget visitors are not verified, so their conversations use 72 hours, which may be too lenient for a paying customer who did not sign in.
- **Cron granularity.** The checker runs every 10 minutes, so a warning can come up to 10 minutes late; for Business (4 hours) that is 4% of the target.
- **One file, two writers.** The agent and the checker both write the SQLite file (WAL mode, 5 s busy timeout). At this lab's volume that is fine; a busier operation would move events to Postgres.
