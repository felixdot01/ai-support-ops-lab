#!/usr/bin/env bash
# Open ports 80 and 443 to Cloudflare's IP ranges only (Lab 7). SSH is never touched.
#
#   sudo bash infra/firewall/cloudflare-ufw.sh            # dry run: prints what it would change, changes nothing
#   sudo bash infra/firewall/cloudflare-ufw.sh --apply    # changes the firewall
#
# What --apply does, in this order, so the site never loses Cloudflare:
#   1. downloads the official lists (https://www.cloudflare.com/ips-v4 and ips-v6) and checks every line is a CIDR
#   2. adds "allow tcp 80,443 from <range>" for each range (comment "cloudflare"); existing rules are skipped
#   3. removes "cloudflare" rules for ranges that are no longer on the lists
#   4. only then removes the open rules for 80 and 443 (any form: 80, 80/tcp, http, ...)
# Run it again when Cloudflare announces new ranges; it only adds and removes the difference.
#
# Roll back (open 80 and 443 to everyone again, as before Lab 7):
#   sudo ufw allow 80/tcp && sudo ufw allow 443/tcp
#
# Docker note: ports published by Docker skip UFW. Caddy uses the host network, so UFW applies to it, and the
# other services listen on 127.0.0.1 only. Check with: sudo ss -tlnp | grep -v 127.0.0.1
set -euo pipefail

UFW="${UFW:-ufw}"
UFW_DEFAULTS="${UFW_DEFAULTS:-/etc/default/ufw}"
CF_URL="${CF_URL:-https://www.cloudflare.com}"
MIN_V4="${MIN_V4:-10}"
MIN_V6="${MIN_V6:-5}"
APPLY=false
case "${1:-}" in
  --apply) APPLY=true ;;
  "" | --dry-run) ;;
  *) echo "usage: cloudflare-ufw.sh [--dry-run | --apply]" >&2; exit 2 ;;
esac

run() {
  if $APPLY; then
    echo "+ ufw $*"
    "$UFW" "$@"
  else
    echo "would run: ufw $*"
  fi
}

status="$("$UFW" status)"
grep -q '^Status: active' <<< "$status" || { echo "UFW is not active; nothing to do" >&2; exit 1; }
# refuse to touch a firewall that has no SSH rule: a mistake later could lock the maintainer out
grep -Eq '^(22|22/tcp|OpenSSH)[[:space:]]+ALLOW' <<< "$status" \
  || { echo "no ALLOW rule for SSH (22 or OpenSSH) in 'ufw status'; stopping" >&2; exit 1; }

fetch() { curl -fsS --max-time 20 --proto '=https' "$CF_URL/$1"; }
v4="$(fetch ips-v4)" || { echo "could not download $CF_URL/ips-v4; nothing changed" >&2; exit 1; }
v6="$(fetch ips-v6)" || { echo "could not download $CF_URL/ips-v6; nothing changed" >&2; exit 1; }

CIDR4='^([0-9]{1,3}\.){3}[0-9]{1,3}/[0-9]{1,2}$'
CIDR6='^[0-9a-f:]+/[0-9]{1,3}$'
ranges=()
while read -r r; do
  [[ -z "$r" ]] && continue
  [[ "$r" =~ $CIDR4 ]] || { echo "unexpected line in ips-v4: $r" >&2; exit 1; }
  ranges+=("$r")
done <<< "$v4"
n4=${#ranges[@]}
v6_ranges=()
while read -r r; do
  [[ -z "$r" ]] && continue
  [[ "$r" =~ $CIDR6 ]] || { echo "unexpected line in ips-v6: $r" >&2; exit 1; }
  v6_ranges+=("$r")
done <<< "$v6"
n6=${#v6_ranges[@]}
(( n4 >= MIN_V4 && n6 >= MIN_V6 )) \
  || { echo "only $n4 IPv4 and $n6 IPv6 ranges downloaded; expected at least $MIN_V4 and $MIN_V6; nothing changed" >&2; exit 1; }
echo "Cloudflare ranges: $n4 IPv4, $n6 IPv6"
# UFW refuses IPv6 rules when IPV6=no. The DNS record is an A record, so Cloudflare reaches the origin over IPv4.
if grep -q '^IPV6=yes' "$UFW_DEFAULTS" 2> /dev/null; then
  ranges+=("${v6_ranges[@]}")
else
  echo "note: IPv6 is off in $UFW_DEFAULTS, so only the IPv4 ranges are added"
fi

added="$("$UFW" show added)"
# `ufw show added` prints a rule as: ufw allow from <range> to any port 80,443 proto tcp comment 'cloudflare'
CF_RULE="^ufw allow from ([^ ]+) to any port 80,443 proto tcp comment 'cloudflare'$"
present() { grep -Fxq -- "ufw allow from $1 to any port 80,443 proto tcp comment 'cloudflare'" <<< "$added"; }

# 1. allow Cloudflare first
for r in "${ranges[@]}"; do
  present "$r" || run allow proto tcp from "$r" to any port 80,443 comment cloudflare
done

# 2. drop ranges Cloudflare no longer uses
while read -r line; do
  [[ "$line" =~ $CF_RULE ]] || continue
  r="${BASH_REMATCH[1]}"
  printf '%s\n' "${ranges[@]}" | grep -Fxq -- "$r" || run delete allow proto tcp from "$r" to any port 80,443
done < <(grep -E "$CF_RULE" <<< "$added" || true)

# 3. close the open rules, last
while read -r line; do
  read -r -a rule <<< "${line#ufw }"
  run delete "${rule[@]}"
done < <(grep -E '^ufw allow (80|443|80/tcp|443/tcp|http|https|80,443/tcp|80,443)$' <<< "$added" || true)

if $APPLY; then
  echo "done. Check the site through Cloudflare, then that direct access fails (see the runbook)."
else
  echo "dry run: nothing changed. Run again with --apply."
fi
echo "roll back: sudo ufw allow 80/tcp && sudo ufw allow 443/tcp"
