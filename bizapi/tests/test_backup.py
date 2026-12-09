"""Backup and restore of the refund-request database (Lab 7)."""
import io
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

from conftest import KEY
from hefstai_bizapi import backup
from hefstai_bizapi.app import create_app


def live_db(tmp_path, refunds=(("cus_001", "inv_1001"), ("cus_002", "inv_2001"))):
    """A running API with requests in a WAL database, like the volume on the server. The client stays open."""
    path = tmp_path / "live.sqlite3"
    client = TestClient(create_app(KEY, db_path=str(path)), headers={"X-API-Key": KEY})
    for customer_id, invoice_id in refunds:
        r = client.post(f"/customers/{customer_id}/refund-requests", json={"invoice_id": invoice_id, "reason": "x"})
        assert r.status_code == 202
    return path, client


def test_dump_while_the_api_runs_then_restore_serves_the_same_requests(tmp_path):
    path, client = live_db(tmp_path)
    copy = tmp_path / "copy.sqlite3"
    assert backup.dump(path, copy) == 2
    assert not (tmp_path / "copy.sqlite3-wal").exists()  # one self-contained file

    restored = TestClient(create_app(KEY, db_path=str(copy)), headers={"X-API-Key": KEY})
    assert restored.get("/customers/cus_001/refund-requests").json() == \
        client.get("/customers/cus_001/refund-requests").json()
    assert backup.check(copy) == {"refund_requests": 2, "customers": 2, "served_by_api": 2}


def test_check_does_not_change_the_backup(tmp_path):
    path, _ = live_db(tmp_path)
    copy = tmp_path / "copy.sqlite3"
    backup.dump(path, copy)
    before = copy.read_bytes()
    backup.check(copy)
    assert copy.read_bytes() == before


def test_empty_database_is_a_valid_backup(tmp_path):
    path, _ = live_db(tmp_path, refunds=())
    copy = tmp_path / "copy.sqlite3"
    assert backup.dump(path, copy) == 0
    assert backup.check(copy)["refund_requests"] == 0


@pytest.mark.parametrize("content", [b"", b"not a database at all", b"SQLite format 3\x00" + b"\x00" * 200])
def test_check_rejects_files_that_are_not_a_backup(tmp_path, content):
    bad = tmp_path / "bad.sqlite3"
    bad.write_bytes(content)
    with pytest.raises((backup.BackupError, sqlite3.DatabaseError)):
        backup.check(bad)


def test_check_rejects_a_database_without_refund_requests(tmp_path):
    other = tmp_path / "other.sqlite3"
    db = sqlite3.connect(other)
    db.execute("CREATE TABLE t (x)")
    db.commit()
    db.close()
    with pytest.raises(backup.BackupError):
        backup.check(other)


def test_cli_dump_streams_a_valid_copy_and_prints_only_counts(tmp_path, monkeypatch, capsys):
    path, _ = live_db(tmp_path)
    monkeypatch.setenv("BIZAPI_DB_PATH", str(path))
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", type("S", (), {"buffer": out})())
    assert backup.main(["dump"]) == 0
    copy = tmp_path / "streamed.sqlite3"
    copy.write_bytes(out.getvalue())
    assert copy.read_bytes().startswith(backup.SQLITE_MAGIC)
    assert backup.count_requests(copy) == 2
    assert "2 refund requests" in capsys.readouterr().err


def test_cli_check_output_has_counts_and_no_customer_text(tmp_path, capsys):
    path, client = live_db(tmp_path, refunds=())
    client.post("/customers/cus_001/refund-requests", json={"invoice_id": "inv_1001", "reason": "secret reason"})
    copy = tmp_path / "copy.sqlite3"
    backup.dump(path, copy)
    assert backup.main(["check", str(copy)]) == 0
    out = capsys.readouterr().out
    assert "1 refund requests" in out and "secret reason" not in out and "cus_001" not in out


def test_cli_refuses_without_a_database_path(monkeypatch, capsys):
    monkeypatch.delenv("BIZAPI_DB_PATH", raising=False)
    assert backup.main(["dump"]) == 1
    assert backup.main(["nonsense"]) == 2
