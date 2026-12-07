#!/usr/bin/env bash
# Install or update the read-only lab-ops gate. Run on the VPS with sudo, from the repo:
#
#   sudo bash infra/ops/install.sh /path/to/claude_ops_ed25519.pub
#
# Creates the claude-ops user (no password, no sudo except lab-ops, not in the docker
# group), installs lab-ops and lab-ops-gate as root-owned files, the sudoers rule and a
# forced-command authorized_keys entry. Safe to run again. Without a key argument it
# updates the scripts and keeps the existing authorized_keys.
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
PUBKEY=${1:-}
OPS_USER=claude-ops
LAB_OWNER=${SUDO_USER:?run with sudo from your normal user}
LAB_DIR=$(getent passwd "$LAB_OWNER" | cut -d: -f6)/lab

if ! id "$OPS_USER" > /dev/null 2>&1; then
  useradd --system --create-home --shell /bin/sh --comment "read-only lab diagnostics" "$OPS_USER"
  passwd -l "$OPS_USER" > /dev/null
  echo "created user $OPS_USER"
fi
if id -nG "$OPS_USER" | tr ' ' '\n' | grep -qxE 'docker|sudo|adm'; then
  echo "$OPS_USER is in docker, sudo or adm: remove it first (gpasswd -d $OPS_USER <group>)" >&2
  exit 1
fi

install -o root -g root -m 0755 "$HERE/lab-ops" /usr/local/bin/lab-ops
install -o root -g root -m 0755 "$HERE/lab-ops-gate" /usr/local/bin/lab-ops-gate

if [[ ! -f /etc/lab-ops.conf ]]; then
  install -o root -g root -m 0644 /dev/null /etc/lab-ops.conf
  echo "LAB_DIR=$LAB_DIR" > /etc/lab-ops.conf
  echo "wrote /etc/lab-ops.conf (LAB_DIR=$LAB_DIR)"
fi

tmp=$(mktemp)
install -m 0440 "$HERE/sudoers.lab-ops" "$tmp"
visudo -cqf "$tmp" || { rm -f "$tmp"; echo "sudoers rule failed validation, nothing changed" >&2; exit 1; }
install -o root -g root -m 0440 "$tmp" /etc/sudoers.d/lab-ops
rm -f "$tmp"

if [[ -n "$PUBKEY" ]]; then
  [[ -f "$PUBKEY" ]] || { echo "$PUBKEY not found" >&2; exit 1; }
  key=$(head -n 1 "$PUBKEY")
  [[ "$key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [^\"]*)?$ ]] || { echo "expected one ssh-ed25519 public key" >&2; exit 1; }
  home=$(getent passwd "$OPS_USER" | cut -d: -f6)
  # root owns the directory and the file, so the user cannot add a key without the forced command
  install -d -o root -g "$OPS_USER" -m 0750 "$home/.ssh"
  printf 'restrict,command="/usr/local/bin/lab-ops-gate" %s\n' "$key" > "$home/.ssh/authorized_keys"
  chown root:"$OPS_USER" "$home/.ssh/authorized_keys"
  chmod 0640 "$home/.ssh/authorized_keys"
  echo "authorized_keys set (forced command, no shell, no forwarding)"
fi

if sshd -T 2>/dev/null | grep -qi '^allowusers '; then
  sshd -T | grep -qiE "^allowusers .*\b$OPS_USER\b" \
    || echo "NOTE: sshd has AllowUsers without $OPS_USER; add it in /etc/ssh/sshd_config.d/ and reload ssh"
fi

echo "done. Test from your computer: ssh <alias> status"
