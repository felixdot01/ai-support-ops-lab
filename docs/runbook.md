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

```bash
mkdir -p ~/backups && chmod 700 ~/backups
docker compose exec -T postgres pg_dump -U postgres chatwoot_production \
  | gzip > ~/backups/chatwoot-$(date +%F).sql.gz
ls -lh ~/backups
```

Pending: schedule with cron and copy offsite. Never commit backups.

## Restore

Test on a spare instance first when possible.

```bash
docker compose stop rails sidekiq
gunzip -c ~/backups/chatwoot-YYYY-MM-DD.sql.gz | docker compose exec -T postgres psql -U postgres -d chatwoot_production
docker compose start rails sidekiq
```

For a clean restore, drop and recreate the database first.

## Update

1. Take a backup (above)
2. `docker compose pull`
3. `docker compose up -d`
4. `docker compose run --rm rails bundle exec rails db:chatwoot_prepare`
5. Check logs and the widget

Because the image tag is `:latest`, read the Chatwoot release notes first. Pinning a version is planned.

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
| Site returns a Cloudflare error | Caddy running? `docker ps`; SSL mode Full; A record proxied |
| Locked out of SSH | Use the provider's console; do not re-enable password login |
