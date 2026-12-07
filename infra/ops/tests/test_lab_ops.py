"""Tests for the read-only lab-ops gate. No Docker, sudo or root needed.

lab-ops pins PATH for safety, so the tests run a copy without that line and put a
fake `docker` first on PATH. The gate is only tested on what it refuses, which
happens before it calls sudo.
"""
import os
import stat
import subprocess
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]

FAKE_DOCKER = """#!/bin/sh
case "$1" in
  ps) echo abc123 ;;
  logs) cat "$FAKE_LOG" ;;
  inspect)
    case "$3" in
      *Labels*) echo "v1.2.3" ;;
      *Name*) printf '/chatwoot-rails-1\\tchatwoot/chatwoot:latest\\n' ;;
      *) echo "sha256:imageid" ;;
    esac ;;
  image) echo "chatwoot/chatwoot@sha256:0000" ;;
  exec)
    case "$3" in
      grep) echo "  version: '4.1.0'" ;;
      postgres) echo "postgres (PostgreSQL) 16.9" ;;
      psql) echo "0.8.0" ;;
      redis-server) echo "Redis server v=7.4.2" ;;
      python) echo "Python 3.12.11" ;;
    esac ;;
  *) exit 0 ;;
esac
"""


@pytest.fixture
def lab(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(docker.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "lab-ops"
    script.write_text("".join(
        line for line in (OPS / "lab-ops").read_text().splitlines(keepends=True)
        if not line.startswith("export PATH=")
    ))
    (tmp_path / "lab").mkdir()
    (tmp_path / "backups").mkdir()
    conf = tmp_path / "lab-ops.conf"
    conf.write_text(f"LAB_DIR={tmp_path / 'lab'}\nBACKUP_DIR={tmp_path / 'backups'}\n")
    log = tmp_path / "container.log"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "LAB_OPS_CONF": str(conf),
           "FAKE_LOG": str(log)}

    def run(*args):
        return subprocess.run(  # noqa: S603  fixed script and arguments from the tests
            ["bash", str(script), *args], check=False, capture_output=True, text=True, env=env, timeout=20,  # noqa: S607
        )

    run.log = log
    run.backups = tmp_path / "backups"
    return run


@pytest.mark.parametrize("args", [
    ["logs", "web"], ["logs", "agent", "0"], ["logs", "agent", "501"], ["logs", "agent", "010"],
    ["logs", "agent", "5;id"], ["status", "extra"], ["drop-database"], ["logs", "agent", "5", "x"],
])
def test_refuses_bad_arguments(lab, args):
    r = lab(*args)
    assert r.returncode == 2, r.stderr


def test_logs_are_redacted(lab):
    lab.log.write_text("\n".join([
        'GET /widget?website_token=abcDEF123456 200',  # gitleaks:allow (fake value for the test)
        'Authorization: Bearer abc.def.ghi',
        '{"password": "hunter2hunter2", "event": "message_created"}',
        'key sk-ant-api03-xxxxxxxxxxxx',
        'from customer jane.doe@example.com at 203.0.113.7',
        'sha 0123456789abcdef0123456789abcdef01234567',
        '{"reason": "answered", "cost_usd": 0.0003}',
    ]) + "\n")
    out = lab("logs", "rails", "50").stdout
    for secret in ("abcDEF123456", "abc.def.ghi", "hunter2", "sk-ant", "jane.doe", "203.0.113.7",
                   "0123456789abcdef0123456789abcdef"):
        assert secret not in out
    assert '"reason": "answered"' in out and "cost_usd" in out


def test_cost_today_sums_answer_and_triage(lab):
    lab.log.write_text('{"cost_usd": 0.0003}\n{"triage_cost_usd": 0.0002}\n{"reason": "handoff"}\n')
    assert "USD 0.0005 over 2 model calls" in lab("cost-today").stdout


def test_backup_status(lab):
    assert "no backup sets" in lab("backup-status").stdout
    for name in ("SHA256SUMS-20261207T030000Z", "hefstai_kb-20261207T030000Z.dump"):
        (lab.backups / name).write_text("x")
    out = lab("backup-status").stdout
    assert "sets kept:  1" in out and "hefstai_kb-20261207T030000Z.dump" in out
    assert "WARNING" not in out


@pytest.mark.parametrize("request_", [
    "status; id", "logs agent $(id)", "logs `id`", "Status", "status && id", "logs agent 5 extra",
    "x" * 65, "status\nid", "../../bin/sh",
])
def test_gate_refuses(request_):
    env = {**os.environ, "SSH_ORIGINAL_COMMAND": request_, "SSH_CLIENT": "192.0.2.1 5000 22"}
    r = subprocess.run(  # noqa: S603  fixed script; the request goes through the environment
        ["sh", str(OPS / "lab-ops-gate")], check=False, capture_output=True, text=True, env=env, timeout=10,  # noqa: S607
    )
    assert r.returncode == 2
    assert r.stderr.startswith("refused")


def test_versions_shows_digests_and_running_versions(lab):
    out = lab("versions").stdout
    assert "chatwoot/chatwoot@sha256:0000" in out
    for expected in ("chatwoot: version: '4.1.0'", "PostgreSQL) 16.9", "pgvector: 0.8.0", "v=7.4.2", "Python 3.12.11"):
        assert expected in out
