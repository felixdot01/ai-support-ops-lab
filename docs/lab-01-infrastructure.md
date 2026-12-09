# Lab 1: Infrastructure and helpdesk

Status: done. Backups were automated later with a [script](../infra/backup/backup.sh) ([runbook](runbook.md#backup)).

## Problem

An AI support operation needs a real helpdesk to work on: a place where customers write, agents answer and, later, an AI agent helps. It must be cheap (EUR 10 to 15 per month), reachable over HTTPS on my own domain, and safe enough to leave on the internet.

## Decision

- Self-host Chatwoot with Docker Compose on one VPS ([why this VPS](decisions/001-vps-provider.md))
- Put Cloudflare in front for DNS and proxying
- Use Caddy as the reverse proxy on the server
- Harden the server before installing anything

## Steps

### 1. Server hardening

`<VPS_IP>` stands for the server address.

1. Created an ed25519 SSH key and a non-root sudo user
2. `apt update && apt upgrade`
3. Firewall: UFW allowing only OpenSSH, 80 and 443
4. Disabled root login and password authentication with a drop-in file, `/etc/ssh/sshd_config.d/10-hardening.conf`:
   ```
   PermitRootLogin no
   PasswordAuthentication no
   ```
5. Installed Docker with the official script (`get.docker.com`)

### 2. Domain and DNS

- Registered `hefstai.com` at Namecheap and moved the nameservers to Cloudflare (Free plan)
- Kept the imported records (MX and SPF for email forwarding)
- Added an `A` record `support.hefstai.com` pointing to `<VPS_IP>`, proxied
- Cloudflare SSL/TLS mode: Full

### 3. Chatwoot

In `~/lab/chatwoot`: the official `docker-compose.production.yaml` and a `.env`. Edited values (see [`.env.example`](../.env.example)): `SECRET_KEY_BASE`, `FRONTEND_URL=https://support.hefstai.com`, `FORCE_SSL=true`, `RAILS_ENV=production`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `REDIS_URL` with password. Postgres, Redis and Rails are bound to `127.0.0.1` only.

Secrets were generated and written without being displayed (details in [SECURITY.md](../SECURITY.md)):

```bash
sed -i "s|^SECRET_KEY_BASE=.*|SECRET_KEY_BASE=$(openssl rand -hex 64)|" .env
chmod 600 .env
```

Then `docker compose up -d` and `docker compose run --rm rails bundle exec rails db:chatwoot_prepare`.

### 4. Reverse proxy

Caddy 2 in a container with `network_mode: host`, using `tls internal` and proxying to `127.0.0.1:3000`. Cloudflare in Full mode accepts the internal certificate. Caddy also serves a static page used to test the website widget.

### 5. Chatwoot configuration

Created the admin account and a Website inbox, "Hefstai Lab Support", with a welcome heading and tagline. Chatwoot's built-in AI assistant (Captain) is Enterprise-only and is not used; the lab's own agent arrives in Lab 2.

### 6. Backup

```bash
docker compose exec -T postgres pg_dump -U postgres chatwoot_production | gzip > ~/backups/chatwoot-$(date +%F).sql.gz
```

First dump worked (about 40 KB).

## Troubleshooting case: Postgres crash loop

**Symptom:** the `postgres` container restarted continuously. Logs said the superuser password was not specified.

**Cause:** the compose file hardcoded an empty `POSTGRES_PASSWORD=` on the postgres service, so the value in `.env` was never used.

**Fix:** changed the line to `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}`, checked the result with `docker compose config` (without pasting its output anywhere, since it expands secrets), then recreated the container. After that `db:chatwoot_prepare` created the database.

**Note:** the first run printed a "could not find database" error before the database existed. That was expected and harmless.

**Lesson:** when a container ignores `.env`, read the rendered config (`docker compose config`) before suspecting the application.

## Tests

| Test | Result |
|---|---|
| SSH login as root | Refused |
| SSH login with key as the sudo user | Works |
| Ports from outside | Only 22, 80 and 443 reachable |
| `https://support.hefstai.com` | Loads over HTTPS through Cloudflare |
| Widget end to end: customer message, bot asks for email, human agent replies | Reply received in the widget |
| `pg_dump` backup | File created, 40 KB |

## Result

A working, hardened, HTTPS helpdesk on my own domain for about EUR 11 to 12 per month, ready for the AI agent in Lab 2.

## Limitations

- Cloudflare SSL mode is Full, not Full (Strict), because Caddy uses internal certificates. Lab 7 moves to Full (strict) with an Origin CA certificate and closes the origin to everything but the zone ([Decision 009](decisions/009-lab7-origin-lock-down.md))
- Backups were local and manual in this lab; a script, a restore check and an offsite copy came later ([runbook](runbook.md#backup))
- The Chatwoot image uses the unpinned `:latest` tag, so updates can change behavior. Images were pinned by digest later ([runbook](runbook.md#pinned-versions))
- No monitoring or alerting yet
- UK datacenter
- Postgres is a single instance with no replication
