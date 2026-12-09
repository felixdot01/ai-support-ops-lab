import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hefstai_bizapi.app import create_app  # noqa: E402

KEY = secrets.token_hex(16)  # random per run: no fixed key-like string in the repo


@pytest.fixture
def client():
    return TestClient(create_app(KEY), headers={"X-API-Key": KEY})


@pytest.fixture(autouse=True)
def in_memory_store(monkeypatch):
    """Each test gets a fresh in-memory store, even inside the image, where BIZAPI_DB_PATH points to /data."""
    monkeypatch.delenv("BIZAPI_DB_PATH", raising=False)
    monkeypatch.delenv("BIZAPI_STAFF_KEY", raising=False)
