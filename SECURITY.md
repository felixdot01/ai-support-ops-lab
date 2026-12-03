# Security and publishing hygiene

This repository documents a real, running lab. Nothing in it should let a reader reach the server or the data.

## What is never committed

- Server IP address (written as `<VPS_IP>`)
- Passwords, API tokens, the Chatwoot website token, `SECRET_KEY_BASE`
- SSH keys and fingerprints
- Personal email addresses
- Real `.env` files, database dumps and backups (`.gitignore` blocks these)

The domain `hefstai.com` is public and fine to mention.

## Safe pattern for secrets

Generate the value and write it into `.env` in one step, so it never appears on screen, in shell history output or in a screenshot:

```bash
# generate and write directly into .env
sed -i "s|^SECRET_KEY_BASE=.*|SECRET_KEY_BASE=$(openssl rand -hex 64)|" .env
sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" .env

# restrict access to the file
chmod 600 .env
```

To check that a variable is set without printing it:

```bash
grep -c '^POSTGRES_PASSWORD=.\+' .env   # prints 1 if set
```

If a value is ever shown or pasted somewhere by mistake, treat it as leaked and rotate it.

## Pre-publish checklist

- [ ] `git status` shows no `.env`, `*.sql.gz` or key files
- [ ] Scan the working tree and history for secrets (for example `gitleaks detect` or `trufflehog filesystem .`)
- [ ] `grep -rniE "password|token|secret|api[_-]?key|BEGIN .*PRIVATE" .` shows only placeholders
- [ ] `grep -rnE "([0-9]{1,3}\.){3}[0-9]{1,3}" .` shows no real server IP
- [ ] No personal email address anywhere
- [ ] Screenshots reviewed: blur IPs, emails, tokens, browser tabs and admin URLs
- [ ] Commit author email is the GitHub no-reply address if you want to keep your real email private
- [ ] Read every file once as a stranger before pushing

## Server-side practices used in this lab

- SSH: ed25519 key only, root login and password authentication disabled
- Firewall (UFW): only OpenSSH, 80 and 443 open
- Postgres, Redis and Rails bound to `127.0.0.1`
- Secrets stored in `.env` with mode `600`

## Reporting

If you spot something sensitive in this repository, please open an issue without repeating the sensitive value.
