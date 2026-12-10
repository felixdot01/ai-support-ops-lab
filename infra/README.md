# Infrastructure configuration (Lab 1)

Sanitized reference copies of the server configuration. Secrets live only in `.env` on the server (see [`.env.example`](../.env.example)); no IP addresses, passwords or tokens are stored here.

| File | Server path | Notes |
|---|---|---|
| [`chatwoot/docker-compose.yaml`](chatwoot/docker-compose.yaml) | `~/lab/chatwoot/docker-compose.yaml` | Chatwoot's official `docker-compose.production.yaml`, saved as `docker-compose.yaml` so `docker compose` finds it, with three changes: `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}` (see the troubleshooting case in [Lab 1](../docs/lab-01-infrastructure.md)), images pinned by digest, and the obsolete `version: '3'` line removed. All ports bound to `127.0.0.1` |
| [`chatwoot/labels.rb`](chatwoot/labels.rb) | run from the checkout, not copied | Since Lab 9: registers the 31 labels the agent and the SLA checker set, one color per group, through `rails runner` ([runbook](../docs/runbook.md#lab-9-support-operations-and-analytics)) |
| [`caddy/Caddyfile`](caddy/Caddyfile) | `~/lab/caddy/Caddyfile` | Since Lab 7: a Cloudflare Origin CA certificate (SSL mode Full (strict)) and a required client certificate from the zone (Authenticated Origin Pulls); serves `/widget-test.html` from `/srv`, proxies everything else to `127.0.0.1:3000`. The live file also has the webhook route from Lab 2, kept in [`agent/deploy/Caddyfile.hooks`](../agent/deploy/Caddyfile.hooks) |
| [`caddy/docker-compose.yaml`](caddy/docker-compose.yaml) | `~/lab/caddy/docker-compose.yaml` | Caddy 2 with `network_mode: host`; `./certs` mounted read-only (not committed) |
| [`caddy/make-aop-cert.sh`](caddy/make-aop-cert.sh) | run on your computer | Creates the lab's own CA and the client certificate that Cloudflare presents to the origin |
| [`firewall/cloudflare-ufw.sh`](firewall/cloudflare-ufw.sh) | run on the server | Opens 80 and 443 to Cloudflare's ranges only; dry run by default. Tests: `python -m pytest -q infra/firewall/tests` |

These files were first rebuilt from the Lab 1 notes and the upstream Chatwoot file, then compared with the live files on the server with `diff` (output reviewed with IP addresses and secret values masked) and corrected to match. Remaining differences are comments only, apart from the webhook route above. To check again (never commit `.env`, and do not paste the output of `docker compose config`, which expands secrets):

```bash
diff ~/lab/chatwoot/docker-compose.yaml ~/lab/ai-support-ops-lab/infra/chatwoot/docker-compose.yaml
diff ~/lab/caddy/Caddyfile ~/lab/ai-support-ops-lab/infra/caddy/Caddyfile
diff ~/lab/caddy/docker-compose.yaml ~/lab/ai-support-ops-lab/infra/caddy/docker-compose.yaml
```

Not committed: `~/lab/caddy/site/widget-test.html`, because the Chatwoot widget snippet in it contains the website token, and `~/lab/caddy/certs/`, which holds the origin private key.

## Possible hardening (not applied)

- Mount the Caddyfile read-only (`./Caddyfile:/etc/caddy/Caddyfile:ro`) and `./site:/srv:ro`
- Add a `caddy_config:/config` volume so Caddy's autosaved config survives container recreation

Images are pinned by digest (see the runbook, [Pinned versions](../docs/runbook.md#pinned-versions)).

## Backups

[`backup/backup.sh`](backup/backup.sh) and [`backup/restore-check.sh`](backup/restore-check.sh) are run on the server from the repository checkout (`~/lab/ai-support-ops-lab`). How and when: [runbook](../docs/runbook.md#backup).

## Read-only operations gate

[`ops/`](ops/) holds `lab-ops` (fixed read-only diagnostics), `lab-ops-gate` (the forced command for the `claude-ops` SSH key), the sudoers rule and the installer. Tests: `python -m pytest -q infra/ops/tests`. How to install and revoke: [runbook](../docs/runbook.md#read-only-access-for-ai-agents-lab-ops).
