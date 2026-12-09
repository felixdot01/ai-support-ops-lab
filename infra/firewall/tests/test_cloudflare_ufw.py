"""Tests for cloudflare-ufw.sh with a fake `ufw` and a fake `curl`. No root, firewall or network needed.

The fake ufw keeps its rules in a file and prints `status` and `show added` in the formats of UFW 0.36
(checked against the real tool while writing the script).
"""
import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "cloudflare-ufw.sh"

V4 = ["173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
      "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
      "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22"]
V6 = ["2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
      "2a06:98c0::/29", "2c0f:f248::/32"]

FAKE_UFW = r"""#!/usr/bin/env bash
rules="$FAKE_RULES"
echo "$*" >> "$FAKE_CALLS"
case "$1" in
  status)
    echo "Status: ${FAKE_STATUS:-active}"; echo; echo "To Action From"
    while read -r r; do
      case "$r" in
        "allow OpenSSH") echo "OpenSSH                    ALLOW       Anywhere" ;;
        "allow 22/tcp") echo "22/tcp                     ALLOW       Anywhere" ;;
        "allow "*) echo "${r#allow }                     ALLOW       Anywhere" ;;
      esac
    done < "$rules" ;;
  show)
    echo "Added user rules (see 'ufw status' for running firewall):"
    while read -r r; do
      if [[ "$r" =~ ^allow\ proto\ tcp\ from\ ([^ ]+)\ to\ any\ port\ 80,443\ comment\ cloudflare$ ]]; then
        echo "ufw allow from ${BASH_REMATCH[1]} to any port 80,443 proto tcp comment 'cloudflare'"
      else
        echo "ufw $r"
      fi
    done < "$rules" ;;
  delete)
    shift; want="$*"
    grep -Fxv -- "$want" "$rules" | grep -Fxv -- "$want comment cloudflare" > "$rules.new" || true
    mv "$rules.new" "$rules" ;;
  allow)
    grep -Fxq -- "$*" "$rules" || echo "$*" >> "$rules" ;;
esac
"""

FAKE_CURL = r"""#!/usr/bin/env bash
for a; do last="$a"; done
case "$last" in
  */ips-v4) cat "$FAKE_V4" ;;
  */ips-v6) cat "$FAKE_V6" ;;
esac
"""


@pytest.fixture
def fw(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("ufw", FAKE_UFW), ("curl", FAKE_CURL)):
        f = bin_dir / name
        f.write_text(body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    (tmp_path / "v4").write_text("\n".join(V4) + "\n")
    (tmp_path / "v6").write_text("\n".join(V6) + "\n")
    (tmp_path / "defaults").write_text("IPV6=yes\n")
    rules = tmp_path / "rules"
    rules.write_text("allow OpenSSH\nallow 80/tcp\nallow 443/tcp\n")
    calls = tmp_path / "calls"
    calls.write_text("")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_RULES": str(rules),
           "FAKE_CALLS": str(calls), "FAKE_V4": str(tmp_path / "v4"), "FAKE_V6": str(tmp_path / "v6"),
           "UFW_DEFAULTS": str(tmp_path / "defaults")}

    def run(*args, **extra):
        return subprocess.run(  # noqa: S603  fixed script and arguments from the tests
            ["bash", str(SCRIPT), *args], env={**env, **extra}, capture_output=True, text=True,  # noqa: S607
            check=False, timeout=30)

    return run, rules, calls, tmp_path


def changes(calls):
    return [c for c in calls.read_text().splitlines() if c.split()[0] in ("allow", "delete")]


def test_dry_run_changes_nothing(fw):
    run, rules, calls, _ = fw
    r = run()
    assert r.returncode == 0, r.stderr
    assert changes(calls) == []
    assert "would run: ufw delete allow 80/tcp" in r.stdout and "dry run" in r.stdout


def test_apply_adds_cloudflare_first_then_closes_the_open_rules(fw):
    run, rules, calls, _ = fw
    r = run("--apply")
    assert r.returncode == 0, r.stderr
    done = changes(calls)
    assert len(done) == len(V4) + len(V6) + 2
    assert all(c.startswith("allow proto tcp from") for c in done[:-2])
    assert done[-2:] == ["delete allow 80/tcp", "delete allow 443/tcp"]
    assert "allow OpenSSH" in rules.read_text().splitlines()


def test_second_run_changes_nothing(fw):
    run, _, calls, _ = fw
    run("--apply")
    calls.write_text("")
    assert run("--apply").returncode == 0
    assert changes(calls) == []


def test_ranges_dropped_by_cloudflare_are_removed(fw):
    run, rules, calls, tmp = fw
    run("--apply")
    (tmp / "v4").write_text("\n".join(V4[1:]) + "\n")
    calls.write_text("")
    run("--apply")
    assert changes(calls) == [f"delete allow proto tcp from {V4[0]} to any port 80,443"]


def test_ipv6_off_adds_only_ipv4(fw):
    run, _, calls, tmp = fw
    (tmp / "defaults").write_text("IPV6=no\n")
    r = run("--apply")
    assert "only the IPv4 ranges" in r.stdout
    assert not any(":" in c for c in changes(calls))


@pytest.mark.parametrize("v4, v6", [
    ("", "\n".join(V6)),                                   # download failed or empty
    ("\n".join(V4[:3]), "\n".join(V6)),                    # suspiciously short list
    ("\n".join(V4) + "\n0.0.0.0/0; rm -rf /", "\n".join(V6)),  # junk line
    ("\n".join(V4), "<html>error</html>"),
])
def test_bad_lists_change_nothing(fw, v4, v6):
    run, _, calls, tmp = fw
    (tmp / "v4").write_text(v4)
    (tmp / "v6").write_text(v6)
    r = run("--apply")
    assert r.returncode != 0
    assert changes(calls) == []


def test_refuses_without_an_ssh_rule(fw):
    run, rules, calls, _ = fw
    rules.write_text("allow 80/tcp\nallow 443/tcp\n")
    r = run("--apply")
    assert r.returncode != 0 and "SSH" in r.stderr
    assert changes(calls) == []


def test_refuses_when_ufw_is_inactive(fw):
    run, _, calls, _ = fw
    assert run("--apply", FAKE_STATUS="inactive").returncode != 0
    assert changes(calls) == []


def test_unknown_argument(fw):
    run, *_ = fw
    assert run("--force").returncode == 2
