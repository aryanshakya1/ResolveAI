"""Pytest fixtures for CollectOps sandbox tests."""

from pathlib import Path
import sys
import pytest

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from sandbox_app.collectops.db import get_rw_connection, seed_collectops


@pytest.fixture
def sandbox_conn(tmp_path):
    """Provide a freshly seeded temporary CollectOps SQLite database connection."""
    db_file = tmp_path / "test_collectops.db"
    log_file = tmp_path / "test_collectops.jsonl"
    seed_collectops(db_path=db_file, log_path=log_file)
    conn = get_rw_connection(db_file)
    try:
        yield conn
    finally:
        conn.close()
