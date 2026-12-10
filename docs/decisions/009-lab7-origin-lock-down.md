# Decision 009: Lock the origin down with Full (strict), a zone client certificate and a Cloudflare-only firewall

Date: 9 December 2026. Status: accepted and applied on the server on 9 December 2026 ([Lab 7 deployment](../lab-07-reliability.md#deployment-9-december-2026)); re-checked on 10 December 2026 (see below).

## Context

Since Lab 1, Cloudflare proxies `support.hefstai.com` in SSL mode Full, Caddy serves an internal certificate, and UFW opens 80 and 443 to everyone. Two weaknesses follow:

1. **Full accepts any certificate** from the origin, so Cloudflare cannot tell the real server from an impostor on the path.
2. **The origin answers anyone who knows its IP address.** Cloudflare's protections (the POST-only rule and the rate limit on the webhook, the proxy hiding the IP) can be bypassed by going straight to the server.

The [v2 roadmap](https://claude.ai/artifact/URzmrsdGMgVRG8CjavL2VS) asks for Full (strict) and an origin that only accepts Cloudflare. The options considered:

| Option | What it proves | Cost |
|---|---|---|
| A. UFW allows only Cloudflare's IP ranges | The connection came from Cloudflare, **from any Cloudflare customer**: anyone can add a zone in their own account that points to our IP and pass through | One script; must be re-run when the ranges change |
| B. Global Authenticated Origin Pulls (Cloudflare's shared client certificate) | The same as A: the certificate is shared by all Cloudflare customers | One toggle and Cloudflare's CA file |
| C. Zone-level Authenticated Origin Pulls with our own CA | The connection came through **the hefstai.com zone** | A CA and a client certificate to create (one script) and renew every 2 years |
| D. Cloudflare Tunnel (`cloudflared`), no inbound ports at all | Only the tunnel can reach the origin | A new daemon and token on the server; undoes the Lab 1 design; outside the v2 scope |

## Decision

**A + C, with Full (strict)**:

- Caddy serves a Cloudflare **Origin CA certificate** (free, 15 years), so Cloudflare can run in **Full (strict)**.
- Caddy **requires the zone's own client certificate** (`client_auth` with `require_and_verify`); the CA is ours, created by [`make-aop-cert.sh`](../../infra/caddy/make-aop-cert.sh) on the maintainer's computer.
- **UFW opens 80 and 443 only to Cloudflare's ranges** ([`cloudflare-ufw.sh`](../../infra/firewall/cloudflare-ufw.sh)). SSH is unchanged.

## Why

- C is the only option short of a tunnel that ties the traffic to our zone; B and A alone do not.
- A on top of C keeps scanners and floods off the TLS handshake entirely and is what the roadmap asked for. Each one covers a failure of the other: a stale IP list cannot open the origin while C holds, and a mistake in the Caddy config still leaves only Cloudflare able to connect.
- D is the strongest, but it replaces the network design for a gain this lab does not need, and the roadmap kept the proxy.
- The Origin CA certificate is free and long-lived; Let's Encrypt would need a DNS-01 challenge with a Cloudflare API token on the server (a secret with write access to DNS), which is a worse trade for a certificate only Cloudflare has to trust.

## Consequences

- Visitors cannot reach the origin without Cloudflare; the widget test page and the webhook keep working because they go through Cloudflare.
- Two things to renew: the client certificate every 2 years (Cloudflare emails 30 and 14 days before), and the IP list when Cloudflare announces changes (re-run the script; it only adds and removes the difference).
- The CA key never touches the server; losing it only means creating a new CA and certificate.
- Rollback is per layer and quick: Full instead of Full (strict); the previous Caddyfile; `ufw allow 80/tcp` and `ufw allow 443/tcp`.
- If zone-level Authenticated Origin Pulls with an uploaded certificate is not available on the Free plan when it is applied, fall back to B with Cloudflare's CA and record the weaker guarantee in Lab 7; A still applies.

## Verification (10 December 2026)

An external security review read the old status line and flagged the lock-down as possibly missing. Re-checked on the server, read-only:

| Check | Result |
|---|---|
| UFW default policy | deny incoming, deny routed |
| UFW rules open to anyone | SSH only (IPv4 and IPv6) |
| UFW rules for 80 and 443 | 22, all Cloudflare ranges |
| Public listening sockets | 22 (sshd), 80 and 443 (Caddy) |
| Caddyfile | `client_auth` with `mode require_and_verify` and the zone CA as `trust_pool` |
| TLS to the origin without the client certificate (`curl --resolve ...:127.0.0.1`) | refused in the handshake (curl exit 56) |
| Through Cloudflare | HTTP 200, `server: cloudflare` |

The server's Caddy still runs the `caddy:2` tag rather than the pinned digest in [`infra/caddy/docker-compose.yaml`](../../infra/caddy/docker-compose.yaml), as noted in Lab 7.
