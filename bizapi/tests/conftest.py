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
