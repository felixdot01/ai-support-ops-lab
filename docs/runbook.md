# Runbook

Commands for the Chatwoot server. Run from `~/lab/chatwoot` unless noted. Replace `<VPS_IP>` and the user with your own values.

## Connect

```bash
ssh <user>@<VPS_IP>
```

## Status, restart, stop

```bash
docker compose ps
docker compose restart            # all services
docker compose restart rails      # one service
docker compose down               # stop (data is kept in volumes)
docker compose up -d              # start
```

## Logs

```bash
docker compose logs --tail=100 rails
docker compose logs -f sidekiq
docker compose logs --tail=100 postgres
```

Caddy is in its own directory, with the same commands.

## Backup

Every 2 days, by hand (or from cron, below). The script dumps `chatwoot_production` and `hefstai_kb` (pg_dump custom format), archives Chatwoot's uploaded files, copies the business API's SQLite file (refund requests, since Lab 7) from the running container with SQLite's online backup API, checks each dump with `pg_restore --list` and the SQLite copy with `PRAGMA integrity_check`, writes SHA-256 checksums and keeps the newest 7 sets (about two weeks). If the business API is not running, that file is skipped with a message. Details at the top of [`backup.sh`](../infra/backup/backup.sh).

```bash
cd ~/lab/ai-support-ops-lab && git pull
bash infra/backup/backup.sh
ls -lh ~/backups
```

Settings, all optional: `KEEP=7`, `BACKUP_DIR=~/backups`, `CHATWOOT_DIR=~/lab/chatwoot`, `STORAGE_VOLUME=chatwoot_storage_data` (check the name with `docker volume ls | grep storage`), `BIZAPI_DIR=~/lab/ai-support-ops-lab/bizapi`, `AGENT_DIR=~/lab/ai-support-ops-lab/agent` (events, Lab 9).

`.env` files are not in the backup: keep the secrets in your password manager. Never commit backups.

### Copy offsite

From your own computer, not the server, so the copy survives losing the VPS:

```bash
mkdir -p ~/hefstai-backups && chmod 700 ~/hefstai-backups
rsync -av <user>@<VPS_IP>:backups/ ~/hefstai-backups/
cd ~/hefstai-backups && for f in SHA256SUMS-*; do sha256sum -c "$f"; done
```

The dumps contain customer conversations: keep that folder on an encrypted disk.

### Schedule (optional)

To run it automatically every 2 days at 03:17 server time, `crontab -e` and add:

```
17 3 */2 * * bash $HOME/lab/ai-support-ops-lab/infra/backup/backup.sh >> $HOME/backups/backup.log 2>&1
```

## Restore

### Check a backup (safe, run after the first backup and then monthly)

Restores one dump into a scratch database, counts tables and rows, then drops it. The live databases are not touched.

```bash
bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/hefstai_kb-<timestamp>.dump
bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/chatwoot_production-<timestamp>.dump
bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/bizapi-<timestamp>.sqlite3
```

The business API check copies the file to a private temporary folder, starts the API on it in a throwaway container (`hefstai-bizapi:local`, no network, read-only root) and reads every refund request back through the API. It prints counts only; the reasons are customer text.

### Real restore (replaces live data)

Take a fresh backup first, then, from `~/lab/chatwoot`:

```bash
docker compose stop rails sidekiq
docker compose exec -T postgres dropdb -U postgres chatwoot_production
docker compose exec -T postgres createdb -U postgres chatwoot_production
docker compose exec -T postgres pg_restore -U postgres --no-owner -d chatwoot_production < ~/backups/chatwoot_production-<timestamp>.dump
docker compose start rails sidekiq
```

`hefstai_kb` can be rebuilt from Git instead (it only holds the indexed articles): `create-kb-database.sh` and `ingest`, as in [Knowledge base and RAG](#knowledge-base-and-rag-lab-2). To restore the dump instead, stop the agent (`cd ~/lab/ai-support-ops-lab/agent && docker compose stop`), recreate the database with `createdb -U postgres -O kb_app hefstai_kb` and `psql -U postgres -d hefstai_kb -c "CREATE EXTENSION vector"` (only a superuser can create it), then run `pg_restore -U postgres --no-owner --role=kb_app -d hefstai_kb` with the dump on stdin, so the tables belong to `kb_app` again, and start the agent. Uploaded files: `docker run --rm -v chatwoot_storage_data:/data -i --entrypoint tar pgvector/pgvector:0.8.7-pg16@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f -C /data -xzf - < ~/backups/chatwoot-storage-<timestamp>.tar.gz` with Rails and Sidekiq stopped.

Business API (refund requests), from `~/lab/ai-support-ops-lab/bizapi`: check the copy first (above), then stop the service, copy the file into the volume and start it again. The volume name is `bizapi_bizapi_data` (check with `docker volume ls | grep bizapi`):

```bash
docker compose stop bizapi
docker run --rm --network none -v bizapi_bizapi_data:/data -v ~/backups:/backups:ro --entrypoint sh \
  hefstai-bizapi:local -c 'rm -f /data/bizapi.sqlite3-wal /data/bizapi.sqlite3-shm && cp /backups/bizapi-<timestamp>.sqlite3 /data/bizapi.sqlite3'
docker compose start bizapi
```

The `-wal` and `-shm` files belong to the replaced database and must go with it. The command runs as the image's user (uid 1000), which owns the volume; `~/backups` must be readable by that uid, or copy the one file to a readable place first.

## Update

1. Take a backup (above)
2. `docker compose pull`
3. `docker compose up -d`
4. `docker compose run --rm rails bundle exec rails db:chatwoot_prepare`
5. Check logs and the widget

The images are pinned by digest (see [Pinned versions](#pinned-versions)), so `docker compose pull` changes nothing until you change a digest in the compose file. To upgrade Chatwoot: read the release notes, take a backup, pick a `vX.Y.Z` tag, get its digest (`docker buildx imagetools inspect chatwoot/chatwoot:vX.Y.Z`), put it in the compose file, `docker compose up -d`, then `db:chatwoot_prepare`. Check the result with `ssh hefstai-ops versions`.

## Pinned versions

Every image is pinned by digest, so a rebuild or `docker compose pull` cannot change what runs without a change in Git. Versions running on 2026-12-07 (read with `ssh hefstai-ops versions`):

| Component | Version | Where it is pinned |
|---|---|---|
| Chatwoot (Rails, Sidekiq) | 4.20.3 | `infra/chatwoot/docker-compose.yaml`, by digest of the image that was running (the `:latest` of that day) |
| Postgres + pgvector | 16.16 + 0.8.7 | `infra/chatwoot/docker-compose.yaml`, tag `0.8.7-pg16` + digest |
| Redis | 8.12.0 | `infra/chatwoot/docker-compose.yaml`, tag `8.12.0-alpine` + digest |
| Caddy | 2.11.9 | `infra/caddy/docker-compose.yaml`, tag + digest |
| Python (agent, indexer) | 3.12.16 | `agent/Dockerfile`, `rag/Dockerfile`, tag + digest |

The digests are the ones the VPS was already running, so the versions do not change. Compose still recreates every container whose `image:` line changed, so applying it means 1 to 2 minutes of downtime: take a backup first, then `docker compose up -d` and check with `ssh hefstai-ops status`. Dependabot proposes updates in pull requests (patch updates for Python, new tags for the others); each one needs a backup and a look at the release notes before merging.

## System updates

```bash
sudo apt update && sudo apt upgrade
sudo reboot   # if a kernel update requires it
```

## Common problems

| Symptom | Check |
|---|---|
| Container ignores `.env` values | `docker compose config` and look for hardcoded values (do not share the output) |
| Postgres restarting | `docker compose logs postgres`, check the password setting |
| Site returns a Cloudflare error | Caddy running? `docker ps`; SSL mode Full (strict) since Lab 7; A record proxied |
| Cloudflare error 526 (invalid SSL certificate) | Full (strict) and the origin does not serve the Origin CA certificate: `ls ~/lab/caddy/certs`, `docker compose logs caddy`. Quick relief: SSL mode back to Full |
| Cloudflare error 525 (SSL handshake failed) or 520 | Caddy requires the client certificate but Authenticated Origin Pulls is off or has another certificate: check the toggle in Cloudflare, or remove the `client_auth` block and reload |
| Cloudflare error 521 or 522 for some visitors | UFW is missing some Cloudflare ranges: `sudo bash infra/firewall/cloudflare-ufw.sh` (dry run shows the difference), then `--apply` |
| Locked out of SSH | Use the provider's console; do not re-enable password login |
| SSH hangs at "Connecting to ... port 22", also from another network and from the provider's browser terminal, while the site works | The provider blocked the IP at its network edge after many quick connections (seen on 9 December 2026 after a series of `ssh` and `scp`). Ask the provider's support or assistant to unblock it. Keep one SSH session open instead of reconnecting for each command |

## Knowledge base and RAG (Lab 2)

Run from `~/lab/ai-support-ops-lab/rag`.

```bash
docker compose run --rm rag hefstai_rag.ingest            # index new and changed articles
docker compose run --rm rag hefstai_rag.ingest --dry-run  # show chunks only
docker compose run --rm rag hefstai_rag.ingest --rebuild  # after changing EMBEDDING_MODEL
docker compose run --rm rag hefstai_rag.search "your question"
docker compose run --rm --entrypoint python rag -m pytest -q
```

After editing an article: pull the change, then run `ingest`. Only changed articles are embedded again. Then confirm nothing is left behind (fast: no model is loaded, exit code 1 when the index is behind):

```bash
docker compose run --rm rag hefstai_rag.ingest --check
```

Run `--check` after every pull that touches `kb/articles` and before any evaluation. An index behind the articles gives confident answers with old facts and no error ([post-mortem](postmortems/2026-12-outdated-article-simulated.md)).

Check the index from the Chatwoot directory (`~/lab/chatwoot`):

```bash
docker compose exec postgres psql -U postgres -d hefstai_kb -c "SELECT article_id, count(*) FROM kb_chunks GROUP BY 1 ORDER BY 1;"
```

The knowledge-base database is included in the [backup](#backup).

| Symptom | Check |
|---|---|
| `KB_DB_PASSWORD is missing` | `rag/.env` exists and the line is set: `grep -c '^KB_DB_PASSWORD=.\+' .env` |
| `password authentication failed for user "kb_app"` | Run `create-kb-database.sh` again; it resets the role password from `.env` |
| `has dimension 384 but the model gives 768` | The model changed: run `ingest --rebuild` |
| Model download fails | Set `EMBEDDING_MODEL=sentence-transformers/paraphrase-multilingual-mpnet-base-v2` in `.env`, then `ingest --rebuild` |
| Container killed (exit code 137) | Out of memory: check `free -m`; the container is capped at 3 GB |

## Support agent (Lab 2)

Run from `~/lab/ai-support-ops-lab/agent`.

```bash
docker compose up -d                 # start
docker compose ps                    # health: "healthy" after the model loads (about a minute)
docker compose logs --tail=50 agent  # one JSON line per message: reason, similarity, tokens, cost_usd
docker compose restart agent         # after changing .env
docker compose down                  # stop; conversations stay with the human team
```

Daily spend from the logs (approximate):

```bash
docker compose logs --since 24h agent | grep -o '"cost_usd": [0-9.e-]*' | awk '{s+=$2} END {printf "USD %.4f\n", s}'
```

### Turn the bot off quickly

- In Chatwoot: **Settings > Inboxes > Hefstai Lab Support > Bot Configuration**, remove the bot. New conversations go straight to the human team.
- Or stop the service: `docker compose down`. Chatwoot's webhook call then fails (429 and 500 are retried up to 3 times) and Chatwoot moves the conversation to the human queue (*open*), so no customer is left with a silent bot.
- Remove the public route: `cd ~/lab/caddy && cat Caddyfile.bak-lab2 > Caddyfile && docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile` (`cat >` keeps the file that is mounted into the container).

### Evaluate after a change

After changing the prompt, the model, `MIN_SIMILARITY`, the retrieval or the articles, run the evaluation and compare with [the last results](lab-02-evaluation.md#results-first-run-december-2026):

```bash
docker compose build
docker compose run --rm agent python -m hefstai_agent.evaluate --show-failures 2>&1 | grep -v -i "http request"
```

About 3 to 5 minutes and USD 0.01 per run (capped at USD 0.25). Only ids and checks are printed; failed answers are cut to 300 characters.

### Rotate the Anthropic API key (before it expires)

1. Create a new key in the Anthropic Console (same workspace, spend limit still set).
2. `bash scripts/set-secret.sh ANTHROPIC_API_KEY` and paste the new key.
3. `docker compose up -d --force-recreate agent` and send a test message in the widget.
4. Delete the old key in the Console.

The same steps rotate `CHATWOOT_BOT_TOKEN` (reset it on the bot in Chatwoot) and `CHATWOOT_WEBHOOK_SECRET`.

| Symptom | Check |
|---|---|
| Every webhook gets 401 in the logs (`bad_signature`) | Secret in `.env` matches the bot's secret; server clock (`timedatectl`); Chatwoot version signs bot webhooks |
| Bot never answers, no log lines | Bot connected to the inbox; webhook URL; Caddy route; Cloudflare rules not blocking POST |
| Every message handed off with `low_confidence` | `MIN_SIMILARITY` too high: run `calibrate` again |
| `model_api_status_401` | API key wrong or expired: rotate it |
| `model_api_status_400` with a model error | `ANSWER_MODEL` id |
| `daily_budget_reached` | Expected after `DAILY_BUDGET_USD`; resets at 00:00 UTC |
| Replies never arrive, logs show `chatwoot_error` | Chatwoot forces HTTPS: `CHATWOOT_BASE_URL` must be the loopback URL (`http://127.0.0.1:3000`), where the agent adds `X-Forwarded-Proto: https` |
| Conversations move to *open* with a Chatwoot note that the bot failed, and no bot reply | The webhook failed (agent down, error response or Cloudflare 429) and Chatwoot handed the conversation to the team; check `docker compose ps`, the agent logs and the Cloudflare security events |
| Log has `"fallback": "reply_failed"` | The reply could not be posted to Chatwoot (after retries); the agent added a note and handed off. `chatwoot_errors` lists each failed step. If every step failed, Chatwoot is down or the bot token is wrong: check `docker compose ps` in `~/lab/chatwoot` and the token ([post-mortem](postmortems/2026-12-reply-not-delivered.md)) |
| Lines with `"http_retry"` | A Chatwoot or business API call failed once and was retried (the line has the call and the status). Harmless alone; many in a row mean the service is struggling |
| After a restart, a log line `{"shutdown": "timeout", "left": N}` | N queued messages were not finished in `SHUTDOWN_DRAIN_SECONDS`; those customers got no reply. Look them up in Chatwoot (pending conversations) and answer them |
| Hand-off message in the wrong language | Language comes from the customer's text; very short messages ("ok") default to English |

## Lab 4 flow: turn on and off

Off by default in the code; on in production since 7 December 2026. Order for a first deployment, each step approved by the maintainer: new backup; tag the current images for rollback (`docker tag hefstai-agent:local hefstai-agent:lab3-rollback`, same for `hefstai-rag:local`); rebuild the rag image and run the indexer once so `kb_chunks` gets the `tsv` column and index (adds a column, deletes nothing); enter `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` with `scripts/set-secret.sh`; set `GRAPH_ENABLED=true` and `LANGFUSE_ENABLED=true` in `agent/.env`; rebuild and `docker compose up -d`; send a pricing question, a request for a person and a refund request from the widget; check the traces in Langfuse (one per message, no message text).

Turn off: set both flags to `false` in `agent/.env` and run `docker compose up -d` (the container is recreated; the Lab 3 flow runs again). If the image itself is the problem, retag the rollback image as `hefstai-agent:local` and recreate. The `tsv` column does not affect the old flow. See [Lab 4](lab-04-rag-agent.md#turning-it-on).

## Widget identity validation (before the business API touches real data)

The agent reads a customer's account with the Chatwoot contact `identifier`. Until the widget signs it, anyone can
claim any identifier, so do these steps, in this order, before `BIZAPI_BASE_URL` points to real customer data.
Each step is manual and needs the maintainer.

1. In Chatwoot: **Settings > Inboxes > (website inbox) > Configuration > Identity Validation**. Copy the HMAC token
   into the password manager. It is a secret: never in Git, chat, logs or the page's JavaScript.
2. On the server that renders the logged-in page, compute
   `identifier_hash = hex(HMAC-SHA256(HMAC token, identifier))` and pass it to the widget:
   `window.$chatwoot.setUser(identifier, { identifier_hash, name, email })`.
   [`hefstai_agent/identity.py`](../agent/hefstai_agent/identity.py) has the same function, tested.
   The lab's widget page is static (served by Caddy), so there is no such server yet. For a test, copy the page to
   your own computer, add the `setUser` call with the hash from step 3 and serve it with
   `python3 -m http.server 8000`. That copy holds a working hash: keep it off the server and out of Git.
3. Check one hash by hand (token typed at a hidden prompt, never on the command line):
   `PYTHONPATH=agent python -m hefstai_agent.identity cus_001`. It must match what the page sends.
4. Open the widget as that user and check that the contact has no "unverified" warning in Chatwoot.
5. Turn on **Require identity validation for all conversations** in the same screen. Chatwoot then rejects a
   `setUser` call with a missing or wrong hash (`PATCH /api/v1/widget/contact/set_user` answers 401). Anonymous
   visitors, with no `setUser`, can still chat; they have no identifier, so the agent reads no account for them.
   Test in a fresh private window each time (private windows share the widget's cookies while any is open):
   the public page without a hash starts an anonymous conversation; in the browser console,
   `window.$chatwoot.setUser('cus_001', { identifier_hash: '0'.repeat(64) })` gets a 401; the signed page joins the
   `cus_001` contact and shows its earlier conversations.
6. Only then connect the business API: [Business API (Lab 6)](#business-api-lab-6).

To roll back, turn the requirement off (step 5) and empty `BIZAPI_BASE_URL` first, so the agent stops reading
accounts. If the HMAC token leaks, reset it in the same screen and redeploy the page with the new one.

## Business API (Lab 6)

The simulated business API runs as its own container on `127.0.0.1:8200`, never behind Caddy. The agent reads
accounts only for contacts that Chatwoot verified in one inbox. Do these steps in order, after the widget identity
validation above; each one needs the maintainer.

1. Backup first (`bash infra/backup/backup.sh`) and tag the current agent image:
   `docker tag hefstai-agent:local hefstai-agent:lab5-rollback` (done on 9 December 2026).
2. Check that this Chatwoot version sends the verified flag. Send a message from the signed test page, then print
   only the flag of that contact's latest conversation (no message text). The widget keeps the contact's history, so
   the message may land in an older conversation: look it up by the identifier, not with `Conversation.last`.
   `docker compose exec -T rails bundle exec rails runner 'c = Conversation.joins(:contact).where(contacts: {identifier: "cus_001"}).order(last_activity_at: :desc).first; puts c.display_id; puts Conversations::EventDataPresenter.new(c).push_data.dig(:meta, :hmac_verified).inspect'`.
   It must print `true`. An anonymous conversation (public page, no hash) prints `false`. If it never prints
   `true`, stop: the agent would never give account data (it fails closed), and the lab doc needs a new plan.
3. Create the shared key, written to `bizapi/.env` and `agent/.env` without showing it:
   `cd ~/lab/ai-support-ops-lab/bizapi && cp .env.example .env && chmod 600 .env && bash scripts/new-key.sh`.
4. Build, test inside the image and start: `docker compose build && docker compose run --rm bizapi python -m pytest -q && docker compose up -d`.
   Check `docker compose ps` shows `healthy`.
5. In `agent/.env`: `BIZAPI_BASE_URL=http://127.0.0.1:8200` and `BIZAPI_INBOX_ID=<id of the website inbox>` (the
   number in the inbox's settings URL). Rebuild and recreate the agent (`cd ../agent && docker compose build && docker compose up -d`).
6. Test from the widget, each in a fresh private window. The bot ignores a conversation a person owns, so first
   resolve the contact's earlier test conversation in Chatwoot. Then: signed page as `cus_001` asks "Quantos créditos me restam?"
   (answer with the numbers and "Fonte: sua conta Hefstai"); public page asks the same (asked to sign in, no
   numbers); signed page asks for a refund of `inv_1002` (request opened, pending approval). Check the agent log
   shows `account_answered`, `account_sign_in` and `refund_request` with no message text or account values.

Roll back: empty `BIZAPI_BASE_URL` in `agent/.env` and recreate the agent (account questions go back to the help
center), then `docker compose down` in `bizapi/`. The `bizapi_data` volume keeps the refund requests; delete it
only on purpose. Rotate the key with `bash scripts/new-key.sh` and recreate both containers.

## Lab 7: reliability

What changed and why: [Lab 7](lab-07-reliability.md). Every step below needs the maintainer, one at a time, in this order. Keep an SSH session open for the whole section, and the Hostinger browser console at hand in case the firewall step goes wrong.

### 1. Deploy the code

```bash
cd ~/lab/ai-support-ops-lab && git pull
docker tag hefstai-agent:local hefstai-agent:lab6-rollback && docker tag hefstai-bizapi:local hefstai-bizapi:lab6-rollback
cd bizapi && docker compose build && docker compose run --rm bizapi python -m pytest -q && docker compose up -d
cd ../agent && docker compose build && docker compose up -d && docker compose ps
```

Rollback: retag the `lab6-rollback` images as `:local` and `docker compose up -d` in each folder. The new agent settings (`HTTP_RETRY_ATTEMPTS`, `HTTP_RETRY_BASE_SECONDS`, `SHUTDOWN_DRAIN_SECONDS`) have defaults, so `agent/.env` needs no change.

### 2. Backup with the business API

```bash
bash ~/lab/ai-support-ops-lab/infra/backup/backup.sh       # now also writes bizapi-<ts>.sqlite3
bash ~/lab/ai-support-ops-lab/infra/backup/restore-check.sh ~/backups/bizapi-<ts>.sqlite3
```

### 3. Certificates (Cloudflare panel and your computer)

1. Cloudflare, **SSL/TLS > Origin Server > Create Certificate**: let Cloudflare generate the key (RSA), hostnames `support.hefstai.com` (and `*.hefstai.com` if you like), 15 years. Copy the certificate into `origin.pem` and the private key into `origin.key` **on the server**, in `~/lab/caddy/certs` (`mkdir -m 700`, then `chmod 600 origin.key`). Paste them with an editor over SSH; never into a chat, a file in Git or a command line. Cloudflare shows the key only once.
2. On your computer: `bash infra/caddy/make-aop-cert.sh ~/hefstai-aop`. Copy `aop-ca.pem` to `~/lab/caddy/certs/aop-ca.pem` on the server. In the December 2026 deployment the script ran on the server instead, in a temporary folder outside `certs`; either way works if the private keys are deleted after step 4.

### 4. Authenticated Origin Pulls on (Cloudflare panel)

**SSL/TLS > Origin Server > Authenticated Origin Pulls**: upload `aop-client.pem` and `aop-client.key` as a zone-level certificate, then turn zone-level Authenticated Origin Pulls on. Then delete both private keys and every temporary copy (`shred -u aop-client.key aop-ca.key`); nothing needs them again, because renewal makes a new pair. This changes nothing yet: Caddy does not ask for a client certificate until step 5. Rollback: turn it off.

### 5. New Caddyfile (still in Full mode)

```bash
cd ~/lab/caddy && cp Caddyfile Caddyfile.bak-lab6
```

Edit `Caddyfile`: replace `tls internal` with the `tls ... { client_auth { ... } }` block from [`infra/caddy/Caddyfile`](../infra/caddy/Caddyfile). Keep the webhook route from Lab 2. Add `- ./certs:/etc/caddy/certs:ro` to the volumes in `docker-compose.yaml` ([reference](../infra/caddy/docker-compose.yaml)). Then:

```bash
docker compose up -d                       # recreates Caddy with the certs mount (a few seconds)
docker compose exec caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
```

Check the site and the widget in a browser, and send one widget message (the bot must answer). Rollback: `cat Caddyfile.bak-lab6 > Caddyfile` (`cat >` keeps the mounted file) and reload.

### 6. Full (strict) (Cloudflare panel)

**SSL/TLS > Overview**: Full (strict). Check the site and the widget again. Rollback: Full.

### 7. Firewall: 80 and 443 only from Cloudflare

```bash
sudo ufw status numbered                                   # note the current rules
sudo bash ~/lab/ai-support-ops-lab/infra/firewall/cloudflare-ufw.sh            # dry run
sudo bash ~/lab/ai-support-ops-lab/infra/firewall/cloudflare-ufw.sh --apply
sudo ss -tlnp | grep -v -e 127.0.0.1 -e '\[::1\]'          # only sshd and Caddy (systemd-resolved on 127.0.0.53/54 is fine)
```

The script refuses to run without an SSH rule and never touches it. Open a **new** SSH session to prove access still works before closing the old one. Rollback: `sudo ufw allow 80/tcp && sudo ufw allow 443/tcp`. Run the script again when [Cloudflare's IP list](https://www.cloudflare.com/ips/) changes.

### 8. Check from your computer

```bash
curl -sI https://support.hefstai.com | head -1                                       # 200 or 302, through Cloudflare
curl -sk -m 10 --resolve support.hefstai.com:443:<VPS_IP> https://support.hefstai.com; echo "exit $?"   # must fail
```

The second command must time out (firewall) and, from a Cloudflare address, would be refused in the handshake (no client certificate). Then send one widget message and check the bot answers.

### Renew the Cloudflare client certificate

Cloudflare emails 30 and 14 days before the zone-level client certificate expires (December 2028). The CA key was deleted, so make a new pair:

1. `bash infra/caddy/make-aop-cert.sh <new-folder>` (computer or server).
2. On the server, add the new `aop-ca.pem` to `~/lab/caddy/certs/aop-ca.pem` **after** the old one (`cat new-ca.pem >> aop-ca.pem`), then reload Caddy. Both CAs are now trusted.
3. Cloudflare, **Authenticated Origin Pulls**: upload the new zone-level certificate and remove the old one. Check the site and the widget.
4. Remove the old CA from `aop-ca.pem`, reload Caddy, check again. Delete both new private keys.

Rollback at any point: put the old `aop-ca.pem` back and reload; the old certificate works until it expires.

### Practise the incidents (local, free)

From the repository root on your computer: `python -m incidents.sim`, then the requests in [`incidents/lab-07.http`](../incidents/lab-07.http). Symptom, diagnosis and fix of each: [Lab 7](lab-07-reliability.md#the-five-incidents).

## Lab 8: AI quality assurance

What changed and why: [Lab 8](lab-08-ai-qa.md). Each step needs the maintainer.

### Knowledge base (done on 9 December 2026, from the Lab 8 branch)

The billing split and the 10 Portuguese translations were indexed from a worktree of the branch, so the live bot
already uses them. After the merge, pull `main` in `~/lab/ai-support-ops-lab` and run the Lab 7 check: it must say
the index is in sync (31 articles). To go back to the 20 English articles, check out the previous commit and run
`hefstai_rag.ingest` again: removed articles are deleted from the index.

### Refund decisions (deployed on 9 December 2026)

1. Backup first (`bash infra/backup/backup.sh`) and tag the images (`lab7-rollback`).
2. `cd ~/lab/ai-support-ops-lab/bizapi && bash scripts/new-staff-key.sh` (writes `BIZAPI_STAFF_KEY` to `bizapi/.env`
   only; the agent never gets it).
3. Rebuild and recreate the business API and the agent; check both are `healthy`.
4. List and decide, inside the container (the customer's reason is never printed):
   `docker compose exec bizapi python -m hefstai_bizapi.staff pending`, then
   `... staff approve ref_0001 --by Felix --note "First payment"` or `... staff deny ref_0001 --by Felix --note "..."`.
5. Test from the signed widget page: ask for a refund, approve it with the CLI, then ask again about the same
   invoice. The bot hands off again without announcing the decision; the private note says "Existing request
   ref_...: approved by Felix on ..."; the log has `refund_existing_status` and no message text. The person answers
   the customer.

Rollback: remove `BIZAPI_STAFF_KEY` and recreate the business API; the staff routes disappear and requests stay
`pending`. Decisions already made stay in SQLite and in the backup.

### Measure a change (paid, with approval)

From a worktree of the branch with the venv active, after re-indexing if `kb/articles` changed:

```bash
( set -a; . ../ai-support-ops-lab/agent/.env; . ../ai-support-ops-lab/rag/.env; set +a; \
  PYTHONPATH=agent:rag python -m hefstai_agent.qa_eval --label NAME --max-usd 0.20 ) 2>&1 | tail -12
```

`qa_judge score --run NAME --max-usd 0.15` adds the judge's KPIs (about USD 0.005 per answer sent). Bring the files
under `agent/eval/runs` back with `tar` and `scp` (or `base64` when small): the server has no write access to GitHub,
on purpose.

## Lab 9: support operations and analytics

What changed and why: [Lab 9](lab-09-support-ops.md). Each step needs the maintainer; nothing here calls a model.

### 1. Deploy the agent with events

1. Backup first (`bash infra/backup/backup.sh`) and tag the agent image (`docker tag hefstai-agent:local hefstai-agent:lab8-rollback`).
2. Pull `main`, then `cd agent && docker compose build && docker compose up -d`. Compose creates the volume
   `agent_events` and sets `EVENTS_DB_PATH=/data/events.sqlite3`; check the agent is `healthy`.
3. Send one message from the widget, then count the rows without printing any:
   `docker compose exec -T agent python -c "import sqlite3; print(sqlite3.connect('/data/events.sqlite3').execute('select count(*) from events').fetchone())"`.
4. Run the backup again: the set now has `events-<ts>.sqlite3`. Check it with
   `bash infra/backup/restore-check.sh ~/backups/events-<ts>.sqlite3`.

Rollback: `docker tag hefstai-agent:lab8-rollback hefstai-agent:local && docker compose up -d`. The volume stays; delete
it only after a backup (`docker volume rm agent_agent_events`).

### 2. SLA checker: token and a first run

1. Try the bot token first (no new user): `docker compose run --rm -T agent python -m hefstai_agent.sla_check`.
   It prints counts only. A `sla_check_error` with `HTTPStatusError` means the bot token cannot list conversations.
2. In that case (it was the case on 10 December 2026) create a Chatwoot user with the **Agent** role (never Administrator), add it to the widget inbox,
   copy its access token from its profile and put it in `agent/.env` as `SLA_CHATWOOT_TOKEN` with
   `bash scripts/set-secret.sh SLA_CHATWOOT_TOKEN` (never paste it in a chat). Run the command again.
3. Check that the conversations list has `waiting_since` and labels: the first run's `open` count must match the
   open conversations in Chatwoot.

Without SMTP the invitation email never arrives. Confirm the user from the Rails console instead
(from `~/lab/chatwoot`: `docker compose exec rails bundle exec rails c`, then `User.find_by(email: '<email>').confirm`) and set its password
there with `IO.console.getpass`, never typed as visible text.

### 3. Prove an alert on the server

1. Register the labels first. Editing labels in the UI drops any label that is not registered, including those the agent
   set. [`labels.rb`](../infra/chatwoot/labels.rb) registers all 31 (team, category, intent, urgency, language, plan, SLA,
   refund) with one color per group, and keeps only `plan-*`, `sla-*` and `refund-over-50` on the sidebar. It is idempotent:
   `cd ~/lab/chatwoot && docker compose exec -T rails bundle exec rails runner "$(cat ~/lab/ai-support-ops-lab/infra/chatwoot/labels.rb)"`
   prints the label count (31 on a clean account). A test checks the script against the labels the agent can set.
2. From the widget, ask for a person; in Chatwoot add the label `plan-business` to that conversation.
3. Run once with a tiny threshold: `docker compose run --rm -T -e SLA_WARN_AT=0.0001 agent python -m hefstai_agent.sla_check`.
4. The conversation gets `sla-warning`, urgent priority and a private note with the due time; the log says
   `"sla_warning": 1`. Resolve the test conversation afterwards.

### 4. Schedule the checker

Every 10 minutes, with `flock` so a slow run never overlaps the next. This replaces any old line and needs no editor:

```
( crontab -l 2>/dev/null | grep -v sla_check; echo '*/10 * * * * cd $HOME/lab/ai-support-ops-lab/agent && flock -n /tmp/sla-check.lock docker compose run --rm -T agent python -m hefstai_agent.sla_check >> $HOME/lab/sla-check.log 2>&1' ) | crontab -
```

Check with `crontab -l` and, after the next run, `tail -1 ~/lab/sla-check.log` (`"errors": 0`). The log has counts and
error types only and grows about 15 KB a day. To stop the alerts, remove the line.

### 5. Dashboard and reports (on your computer)

Copy the newest `events-<ts>.sqlite3` with the [offsite copy](#copy-offsite), then, from the repository with the venv active:

```bash
pip install -r analytics/requirements.txt
streamlit run analytics/hefstai_analytics/dashboard.py -- ~/hefstai-backups/events-<ts>.sqlite3
cd analytics && PYTHONPATH=../agent:. python -m hefstai_analytics.voc ~/hefstai-backups/events-<ts>.sqlite3
PYTHONPATH=../agent:. python -m hefstai_analytics.cost ~/hefstai-backups/events-<ts>.sqlite3 --console-usd <month to date>
```

The events hold no customer text, but they are still operational data: keep the copies out of Git (`*.sqlite3` is ignored).

## Read-only access for AI agents (lab-ops)

An AI agent can diagnose the server without a shell: the `claude-ops` user's SSH key can only run [`lab-ops-gate`](../infra/ops/lab-ops-gate), which accepts a fixed list of read-only commands, writes an audit line to syslog and runs [`lab-ops`](../infra/ops/lab-ops) through `sudo`. `claude-ops` has no password, no shell access, no other `sudo` rule and is not in the `docker` group. Log output is filtered for tokens, keys, emails and IP addresses (best effort); Chatwoot's `rails` and `sidekiq` logs can still contain customer text, which is acceptable here because the lab only has test conversations. Why this design: [Decision 005](decisions/005-ai-assisted-workflow.md).

| Command | Shows |
|---|---|
| `status` | containers, image, state |
| `health` | agent `/healthz`, Chatwoot HTTP status |
| `logs <service> [lines]` | last lines of `agent`, `rails`, `sidekiq`, `postgres`, `redis` or `caddy` (max 500), filtered |
| `resources` | disk, memory, load, Docker disk use |
| `versions` | image, version label and registry digest per container; running Chatwoot, Postgres, pgvector, Redis and Python versions; deployed commit |
| `backup-status` | newest backup set, age, sizes; warns after 60 h |
| `cost-today` | model spend in the last 24 h from the agent logs |
| `kb-stats` | chunks per article in `hefstai_kb` |

### Install

On your computer, create a key used only for this (a passphrase with `ssh-agent` is best):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/claude_ops_ed25519 -C claude-ops
scp ~/.ssh/claude_ops_ed25519.pub <user>@<VPS_IP>:/tmp/
```

On the VPS, from the repository checkout:

```bash
cd ~/lab/ai-support-ops-lab && git pull
sudo bash infra/ops/install.sh /tmp/claude_ops_ed25519.pub && rm /tmp/claude_ops_ed25519.pub
```

The installer does not change `sshd_config`. If it prints a note about `AllowUsers`, add `claude-ops` there and reload ssh, keeping your current session open until a new login works.

Back on your computer, add to `~/.ssh/config`:

```
Host hefstai-ops
    HostName <VPS_IP>
    User claude-ops
    IdentityFile ~/.ssh/claude_ops_ed25519
    IdentitiesOnly yes
```

Test:

```bash
ssh hefstai-ops status
ssh hefstai-ops "logs agent 20"
ssh hefstai-ops "status; id"     # must print "refused"
```

An AI agent uses it from Claude Code on your computer (locally or through Remote Control): it runs `ssh hefstai-ops <command>`. Cloud sessions cannot reach SSH and never hold this key.

### Audit, update and revoke

```bash
sudo journalctl -t lab-ops --since today            # every call and every refusal
sudo bash infra/ops/install.sh                      # after a git pull: update the scripts, keep the key
sudo rm /home/claude-ops/.ssh/authorized_keys       # revoke the key at once
sudo userdel -r claude-ops && sudo rm /etc/sudoers.d/lab-ops /etc/lab-ops.conf /usr/local/bin/lab-ops /usr/local/bin/lab-ops-gate   # remove everything
```

Adding a command means changing `lab-ops` in a pull request, reviewing it, then running the installer again. Commands that change anything (deploy, rollback) are not part of this gate.
