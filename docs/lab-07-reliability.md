# Lab 7: Reliability

Status: done and deployed on 9 December 2026 (see [Deployment](#deployment-9-december-2026)). The server and Cloudflare steps followed the [runbook](runbook.md#lab-7-reliability), one at a time with the maintainer. No paid call was made.

## Problem

Labs 1 to 6 built a working support operation, but some failure paths were never tested:

- The backup covered both Postgres databases and Chatwoot's attachments, but not the business API's SQLite file, where the refund requests live since Lab 6.
- Cloudflare ran in Full mode, which accepts any certificate from the origin, and the origin accepted HTTPS from anyone who knew its IP address, so Cloudflare's rules could be bypassed.
- If the agent could not deliver its reply to Chatwoot, it also skipped the hand-off: the customer waited for a bot that never answered. This happened once for real, in the Lab 2 live test ([post-mortem](postmortems/2026-12-reply-not-delivered.md)).
- Nobody had practised the common incidents: a bad API key, a rate limit, a slow model, a broken webhook, an outdated article.
- What a restart loses was documented as a limitation, but not tested.

## Decision

| Area | Decision |
|---|---|
| Backup | The business API copies its own SQLite file with SQLite's online backup API, inside the running container, and checks the copy (`PRAGMA integrity_check`). The restore check starts a throwaway API on the copy, with no network, and reads every refund request back through the API |
| Origin | Cloudflare Full (strict) with a free Cloudflare Origin CA certificate in Caddy; Caddy requires the zone's own client certificate (zone-level Authenticated Origin Pulls with a CA of our own); UFW opens 80 and 443 only to Cloudflare's ranges. Why both and not a tunnel: [Decision 009](decisions/009-lab7-origin-lock-down.md) |
| Retries | Chatwoot and business API calls retry transient errors (connection, timeout, 429, 502, 503, 504) with exponential backoff and full jitter, at most 3 tries, honouring `Retry-After`, no wait longer than 4 s. A reply is retried only when it certainly did not arrive (connection refused, 429), so a customer never sees it twice. A refund request is never retried. Model calls keep the Anthropic SDK's own retries (same backoff style), with no second retry layer on top |
| Fallback | Each Chatwoot step is isolated. If the reply cannot be delivered, the agent adds a private note ("the customer has not been answered") and hands the conversation to people; the log says `fallback: reply_failed` |
| Restart | On `docker stop` the agent finishes its queue for up to `SHUTDOWN_DRAIN_SECONDS` (8 s; Docker waits 10 s) and logs how many messages were left. What stays in memory is tested and documented, not persisted |
| Outdated article | `hefstai_rag.ingest --check` compares the articles with the index and exits 1 when the index is behind |
| Incidents | A free local simulator runs the real agent against fake Anthropic and Chatwoot APIs over loopback HTTP; a `.http` collection reproduces each incident |

## Steps

1. [`bizapi/hefstai_bizapi/backup.py`](../bizapi/hefstai_bizapi/backup.py): `dump` (online backup to stdout) and `check` (restore a copy and serve it). [`backup.sh`](../infra/backup/backup.sh) adds `bizapi-<ts>.sqlite3` to each set, with its checksum; [`restore-check.sh`](../infra/backup/restore-check.sh) accepts it.
2. [`agent/hefstai_agent/retry.py`](../agent/hefstai_agent/retry.py): the retry policy; the Chatwoot and business API clients use it. `SupportAgent.deliver()` isolates each Chatwoot step and falls back to a person.
3. Shutdown drain in [`app.py`](../agent/hefstai_agent/app.py); restart tests in [`test_restart.py`](../agent/tests/test_restart.py).
4. [`infra/caddy/Caddyfile`](../infra/caddy/Caddyfile) with the origin certificate and `client_auth`; [`make-aop-cert.sh`](../infra/caddy/make-aop-cert.sh) creates the client certificate on the maintainer's computer; [`cloudflare-ufw.sh`](../infra/firewall/cloudflare-ufw.sh) sets the firewall (dry run by default).
5. `ingest --check` in [`rag/hefstai_rag/ingest.py`](../rag/hefstai_rag/ingest.py).
6. The simulator, [`incidents/sim.py`](../incidents/sim.py), and the collection, [`incidents/lab-07.http`](../incidents/lab-07.http).

## The five incidents

Run them yourself: `python -m incidents.sim` from the repository root, then the requests in [`incidents/lab-07.http`](../incidents/lab-07.http) (VS Code REST Client or httpyac). Each one is also a test in [`incidents/tests`](../incidents/tests/test_incidents.py), run in CI.

| Incident | Symptom | Diagnosis | Fix |
|---|---|---|---|
| **401** from the model API | Every question that needs an answer is handed off; customers get the hand-off message | Agent log `"reason": "model_api_status_401"`, one model call per message (a 401 is never retried) | The key is wrong, expired or revoked: rotate it ([runbook](runbook.md#rotate-the-anthropic-api-key-before-it-expires)). Hand-offs keep customers safe meanwhile |
| **429** from the model API | Answers about 2 s slower; under a lasting limit, hand-offs with no other cause | `"reason": "model_rate_limited"` after 3 model calls (first try and 2 SDK retries, which honour `Retry-After`). A single 429 is absorbed: the customer gets the answer about 1 s later | Check usage and limits in the Anthropic Console; lower `MAX_REPLIES_PER_HOUR` if the lab itself causes it. Nothing to fix for a single 429 |
| **Timeout** of the model API | Slow replies, then hand-offs | `"reason": "model_api_connection"` with `ms` near 3 × the client timeout (90 s in production with 30 s and 2 retries; 7 s in the simulator) | Check the [Anthropic status page](https://status.anthropic.com) and the VPS network (`ssh hefstai-ops health`). If it lasts, turn the bot off (runbook) so people answer at once instead of after 90 s |
| **Broken webhook** (secret rotated in Chatwoot, not in `agent/.env`) | No bot reply at all; conversations go straight to the human queue with Chatwoot's "bot failed" note | Agent log `"rejected": "bad_signature"` and no decision lines; the webhook answers 401 | Put the same secret in both places (`scripts/set-secret.sh CHATWOOT_WEBHOOK_SECRET`, recreate the agent). Other causes with the same symptom: agent down, Caddy route missing, Cloudflare rule ([runbook](runbook.md#support-agent-lab-2)) |
| **Outdated article** (article changed, index not rebuilt) | The bot confidently quotes the old fact (EUR 19 after the price became EUR 21), with a correct-looking source line. No error anywhere | `hefstai_rag.ingest --check` exits 1 and names the article (`changed: plans-and-pricing`) | Run `hefstai_rag.ingest`. Prevention: run `--check` after every pull that touches `kb/articles` ([post-mortem](postmortems/2026-12-outdated-article-simulated.md)) |

Two more cases in the collection show the agent's own retries: a single Chatwoot 503 on the hand-off is retried and the log has one `http_retry` line and no error; with Chatwoot down, the reply is sent once (never repeated on a 503), the hand-off is tried 3 times, and the log has `fallback: reply_failed` and the three errors.

The simulator gives the agent a 2 s model timeout instead of 30 s so the timeout case takes seconds, not minutes; everything else is the production code. Its search is a keyword index, not pgvector, and its model is a stub that only answers pricing questions from the sections it receives.

## Restart: what is kept and what is lost

| State | Where it lives | After `docker compose restart agent` or a deploy |
|---|---|---|
| Messages already queued | memory | **Finished** if they fit in 8 s (tested); the rest are lost and counted in the log line `{"shutdown": "timeout", "left": N}` |
| Messages queued when the process is killed (crash, out of memory, `kill -9`) | memory | **Lost**. Chatwoot got 202 and will not resend; the conversation stays with the bot until the customer writes again |
| Duplicate filter (message ids seen in the last hour) | memory | Empty. A redelivered message would be answered twice (tested); Chatwoot only retries 429 and 5xx, which the agent answers before queueing, so this should be rare |
| Rate limits per conversation and per hour, daily spend | memory | Reset (tested). The monthly limit in the Anthropic Console is the hard cap and survives anything |
| Refund requests | SQLite on a volume (business API) | Kept (tested since Lab 6) and now in the backup |
| Conversations, contacts, labels | Chatwoot's Postgres | Kept; in the backup |

Persisting the queue (for example in Redis or SQLite) would close the first two gaps. Not done: one instance, a test helpdesk and a drain on normal stops make it not worth the extra moving part in this lab.

## Tests

| Test | Result |
|---|---|
| Agent unit tests (retry policy, clients, fallback, restart, drain) | 431 passed |
| Business API tests, with backup and restore | 29 passed |
| RAG tests with a throwaway pgvector, including `ingest --check` | 19 passed |
| Incident simulations, including every request of the `.http` collection | 10 passed, about 25 s, free |
| Firewall script with a fake `ufw` | 12 passed |
| End-to-end conversations | 46 passed |
| `backup.sh` bizapi part and `restore-check.sh` against the real image, read-only container, user 1000 | copy made while the API ran; restore served 1 request through the API; a changed byte fails the checksum |
| Caddyfile on `caddy:2.11.9` (pinned digest) with a test origin certificate and a test zone CA | no client certificate: handshake refused; another certificate: refused; zone certificate: 200, proxied to `127.0.0.1:3000`; port 80 redirects to HTTPS |
| `cloudflare-ufw.sh` against real UFW 0.36 in a scratch container | dry run changes nothing; apply adds 15 IPv4 ranges, then deletes `80/tcp` and `443`; a second run changes nothing; a range dropped from the list is deleted; the rollback line restores access |
| ruff, bandit, gitleaks, shellcheck | clean |

## Deployment (9 December 2026)

Each step needed the maintainer and had its own rollback; the order matters. Full commands: [runbook, Lab 7](runbook.md#lab-7-reliability).

1. Pull, rebuild and recreate the business API and the agent (new backup command, retries, fallback, drain). Rollback: the previous image tag.
2. Run `backup.sh` and `restore-check.sh` on the new `bizapi-<ts>.sqlite3`.
3. Create the Origin CA certificate (Cloudflare panel) and the client certificate (`make-aop-cert.sh`, on your computer); copy the public files and the origin key to `~/lab/caddy/certs`.
4. Upload the client certificate in Cloudflare and turn zone-level Authenticated Origin Pulls on. Harmless while Caddy does not ask for it.
5. Install the new Caddyfile (keep the webhook route), `caddy validate`, reload. Still in Full mode. Rollback: the saved Caddyfile.
6. Switch Cloudflare to Full (strict). Rollback: back to Full.
7. `cloudflare-ufw.sh`, dry run, then `--apply`, with an SSH session kept open. Rollback: `sudo ufw allow 80/tcp && sudo ufw allow 443/tcp`.
8. Check from your computer that the site and the widget work, and that `curl -k --resolve support.hefstai.com:443:<VPS_IP> https://support.hefstai.com` fails.

Results:

| Step | Check | Result |
|---|---|---|
| 1. Deploy | `ingest --check`; agent and business API health; one widget question | index in sync (20 articles); both healthy; Pro plan answered with EUR 19 and the source "Plans and pricing". Rollback images tagged `lab6-rollback` |
| 2. Backup | `backup.sh`, then `restore-check.sh` | business API file in the set (1 refund request, 16 KB); restore check passed and served the request |
| 3. Certificates | `openssl` on the server | Origin CA certificate valid until 2041, key matches; client certificate valid until December 2028 |
| 4. Authenticated Origin Pulls | Cloudflare panel | zone-level certificate active, zone-level pulls on |
| 5. Caddyfile | `caddy validate`, reload; `curl` through Cloudflare; `curl --resolve ...:127.0.0.1` on the server | valid; HTTP 200; direct TLS without the client certificate refused (curl exit 56) |
| 6. Full (strict) | `curl` through Cloudflare | HTTP 200 |
| 7. Firewall | dry run, `--apply`, new SSH session, `ss -tlnp` | 15 IPv4 and 7 IPv6 ranges allowed on 80/443, open rules removed; SSH still works; only sshd and Caddy listen publicly |
| 8. From outside | `curl --resolve support.hefstai.com:443:<VPS_IP>` from the maintainer's computer; widget | times out (curl exit 28); the widget answer arrived with its sources |
| Reboot (after step 8, for a kernel update) | restart policies; `docker ps` after boot; `ufw status`; widget | all 7 containers came back by themselves (agent and business API healthy); the 22 Cloudflare rules and no open 80/443 rule; the widget answered correctly |

Two differences from the plan:

- The client certificate and its CA were made with `make-aop-cert.sh` **on the server**, not on the maintainer's computer, and both private keys were deleted (`shred`) right after the upload to Cloudflare, with the temporary copy on the computer. Nothing can sign a new client certificate now, which is fine: renewal makes a new CA and a new client certificate (see [runbook](runbook.md#renew-the-cloudflare-client-certificate)).
- The server's Caddy compose file still uses the `caddy:2` tag, while [`infra/caddy/docker-compose.yaml`](../infra/caddy/docker-compose.yaml) pins a digest. Pinning on the server is left for a quiet moment, because it pulls a new image.

## Limitations

- **The incidents are simulated.** The simulator uses the real agent code, but fake upstreams: a real Chatwoot may behave differently after a webhook failure (the documented behaviour, three tries then the human queue, was observed in Lab 2), and real Anthropic errors can carry details the stub does not.
- **Lost messages on a crash.** See the restart table. A health check restarts the agent, but what was queued is gone.
- **Cloudflare's IP list can change.** The firewall script must be run again when it does; a missing range means some Cloudflare data centres cannot reach the origin (errors 521 or 522 for some visitors). Authenticated Origin Pulls keeps the origin closed even if the list is too wide.
- **Two certificates to renew.** The Origin CA certificate lasts 15 years; the client certificate 2 years (Cloudflare emails 30 and 14 days before). The CA key was deleted after the upload, so renewal means a new CA and a new client certificate.
- **Retries can lengthen a hand-off.** Account answers and refund requests keep their 5 s overall limit, so retries there only help with quick failures (connection refused). The customer lookup for the hand-off note has no overall limit: if the business API hangs, each read can take 3 × 5 s before the note is written without it.
- **No alerting.** Incidents show in the agent log and in Chatwoot, but nothing pages anyone. Lab 9 adds an SLA alert.
- **The outdated-article check is manual.** It runs when someone runs it; it is not in a cron job or the deploy yet.
