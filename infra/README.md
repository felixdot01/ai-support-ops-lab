# Infrastructure configuration (Lab 1)

Sanitized reference copies of the server configuration. Secrets live only in `.env` on the server (see [`.env.example`](../.env.example)); no IP addresses, passwords or tokens are stored here.

| File | Server path | Notes |
|---|---|---|
| [`chatwoot/docker-compose.yaml`](chatwoot/docker-compose.yaml) | `~/lab/chatwoot/docker-compose.yaml` | Chatwoot's official `docker-compose.production.yaml`, saved as `docker-compose.yaml` so `docker compose` finds it, with one change: `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}` (see the troubleshooting case in [Lab 1](../docs/lab-01-infrastructure.md)). All ports bound to `127.0.0.1` |
| [`caddy/Caddyfile`](caddy/Caddyfile) | Caddy directory | `tls internal`, proxy to `127.0.0.1:3000` |
| [`caddy/docker-compose.yml`](caddy/docker-compose.yml) | Caddy directory | Caddy 2 with `network_mode: host` |

These files were rebuilt from the Lab 1 notes and the upstream Chatwoot file, not copied from the server. Before relying on them, compare with the live files and update this folder if they differ (never commit `.env`, and do not paste the output of `docker compose config`, which expands secrets):

```bash
diff ~/lab/chatwoot/docker-compose.yaml ~/lab/ai-support-ops-lab/infra/chatwoot/docker-compose.yaml
```

Known gap: the Chatwoot image uses the unpinned `:latest` tag. Pinning a version is planned.
