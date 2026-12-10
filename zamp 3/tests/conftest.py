"""Shared test setup. Environment is set before any app module is imported."""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Import-time defaults point at a throwaway directory, so nothing touches the real data path.
_SESSION_TMP = tempfile.mkdtemp(prefix="invcheck-test-")
atexit.register(shutil.rmtree, _SESSION_TMP, ignore_errors=True)
os.environ["DATABASE_URL"] = f"sqlite:///{_SESSION_TMP}/test.db"
os.environ["INVOICE_CHECK_DATA_DIR"] = _SESSION_TMP
os.environ["STEP_DELAY_MS"] = "0"
# The offline suite never calls the network, even when .env holds a key. Tests that need the
# AI reader turn this off for themselves with monkeypatch.
os.environ["LLM_DISABLED"] = "1"

import pytest  # noqa: E402


@pytest.fixture
def fresh_db(tmp_path, monkeypatch):
    """New SQLite file with schema and the ASSUMED seed data. Returns the database path."""
    from app import db as db_module

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("INVOICE_CHECK_DATA_DIR", str(data_dir))
    monkeypatch.setenv("STEP_DELAY_MS", "0")

    conn = db_module.connect()
    try:
        db_module.init_schema(conn)
        db_module.seed_from_file(conn, REPO_ROOT / "seed" / "seed.json")
        conn.commit()
    finally:
        conn.close()
    return db_file


@pytest.fixture
def thresholds():
    from app.config import load_thresholds

    return load_thresholds()
