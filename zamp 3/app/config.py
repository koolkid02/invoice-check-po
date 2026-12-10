"""Runtime configuration. Environment is read at call time so tests can monkeypatch it."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent

# Runtime only. Never print or echo any value loaded from .env.
load_dotenv(REPO_ROOT / ".env", override=False)

SQLITE_PREFIX = "sqlite:///"
DEFAULT_DATABASE_URL = "sqlite:///data/invoice_check.db"
THRESHOLDS_PATH = REPO_ROOT / "config" / "thresholds.json"

_DECIMAL_KEYS = {
    "linehaul_tolerance_usd",
    "linehaul_pass_pct",
    "linehaul_reject_pct",
    "fsc_tolerance_usd",
    "total_tolerance_usd",
    "approval_limit_usd",
}
_INT_KEYS = {"max_pages", "max_upload_bytes", "run_step_delay_ms", "llm_timeout_seconds"}

DEFAULT_LLM_MODEL = "gemini-3.8-flash"
_TRUE_WORDS = {"1", "true", "yes"}


def database_path() -> Path:
    """Return the SQLite file path from DATABASE_URL (sqlite:/// form only).

    The URL is never included in the error message.
    """
    url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    if not url.startswith(SQLITE_PREFIX):
        raise RuntimeError("DATABASE_URL must be a sqlite:/// URL in this build")
    path = Path(url[len(SQLITE_PREFIX):])
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path


def data_dir() -> Path:
    raw = os.environ.get("INVOICE_CHECK_DATA_DIR")
    if not raw:
        return REPO_ROOT / "data"
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def upload_dir() -> Path:
    return data_dir() / "uploads"


def llm_settings() -> dict:
    """AI reader settings, read at call time. Values are never printed or logged.

    api_key: GEMINI_API_KEY, else LLM_API_KEY. A blank value counts as absent.
    disabled: true when LLM_DISABLED is 1, true or yes.
    """
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip() or (
        os.environ.get("LLM_API_KEY") or ""
    ).strip()
    model = (os.environ.get("LLM_MODEL") or "").strip() or DEFAULT_LLM_MODEL
    disabled = os.environ.get("LLM_DISABLED", "").strip().lower() in _TRUE_WORDS
    return {"api_key": api_key or None, "model": model, "disabled": disabled}


def load_thresholds(path: Path | None = None) -> dict:
    """Read config/thresholds.json. Money and percent fields become Decimal."""
    source = Path(path) if path else THRESHOLDS_PATH
    raw = json.loads(source.read_text(encoding="utf-8"))
    thresholds: dict = {}
    for key, value in raw.items():
        if key in _DECIMAL_KEYS:
            thresholds[key] = Decimal(str(value))
        elif key in _INT_KEYS:
            thresholds[key] = int(value)
        else:
            thresholds[key] = value
    override = os.environ.get("STEP_DELAY_MS", "").strip()
    if override:
        thresholds["run_step_delay_ms"] = int(override)
    return thresholds
