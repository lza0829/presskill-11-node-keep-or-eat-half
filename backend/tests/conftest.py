from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Must be set before app.config is imported anywhere.
_TEST_DB = Path(tempfile.mkdtemp(prefix="presskill-test-")) / "presskill.db"
os.environ["PRESSKILL_DB"] = str(_TEST_DB)

import pytest  # noqa: E402


@pytest.fixture()
def client():
    """Fresh seeded database per test, read through the HTTP surface."""
    from app.config import DB_PATH
    from app.seed import seed_if_empty
    from app.main import app
    from fastapi.testclient import TestClient

    for suffix in ("", "-wal", "-shm"):
        try:
            Path(str(DB_PATH) + suffix).unlink()
        except FileNotFoundError:
            pass
    seed_if_empty()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
