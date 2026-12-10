"""SQLite access. Each caller opens its own connection; never share one across threads."""
from __future__ import annotations
import json
import sqlite3
from pathlib import Path
from app.config import REPO_ROOT, database_path

SEED_PATH = REPO_ROOT / "seed" / "seed.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS carriers (
    carrier_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    ein          TEXT,
    mc_number    TEXT,
    usdot        TEXT,
    status       TEXT NOT NULL,
    upload_token TEXT UNIQUE,
    currency     TEXT NOT NULL DEFAULT 'USD'
);

CREATE TABLE IF NOT EXISTS loads (
    load_id              TEXT PRIMARY KEY,
    carrier_id           TEXT NOT NULL REFERENCES carriers(carrier_id),
    bol_number           TEXT,
    rate_confirmation_id TEXT,
    agreed_linehaul_usd  TEXT,
    fuel_surcharge_applicable INTEGER DEFAULT 1,
    fsc_basis TEXT DEFAULT 'agreed_linehaul',
    allowed_accessorials TEXT,
    pickup_date          TEXT,
    lane                 TEXT,
    status               TEXT
);

CREATE TABLE IF NOT EXISTS fsc_schedules (
    schedule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    carrier_id TEXT REFERENCES carriers(carrier_id),
    pickup_week TEXT NOT NULL,
    rate_percent NUMERIC NOT NULL,
    UNIQUE(carrier_id, pickup_week)
);

CREATE TABLE IF NOT EXISTS invoices (
    id                TEXT PRIMARY KEY,
    carrier_id        TEXT NOT NULL REFERENCES carriers(carrier_id),
    file_path         TEXT NOT NULL,
    file_name         TEXT,
    invoice_no        TEXT,
    invoice_date      TEXT,
    load_id           TEXT,
    bol_number        TEXT,
    linehaul_usd      TEXT,
    fuel_usd          TEXT,
    accessorials_usd  TEXT,
    total_usd         TEXT,
    extracted         TEXT,
    checks            TEXT,
    agent_outcome     TEXT,
    final_status      TEXT NOT NULL DEFAULT 'pending',
    reviewer_note     TEXT,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_invoice_duplicate_lookup
ON invoices(carrier_id, invoice_no, load_id);

CREATE TABLE IF NOT EXISTS run_log (
    invoice_id  TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    stage       TEXT NOT NULL,
    label       TEXT NOT NULL,
    status      TEXT NOT NULL,
    result      TEXT,
    detail      TEXT,
    updated_at  TEXT,
    PRIMARY KEY (invoice_id, seq)
);

CREATE TABLE IF NOT EXISTS llm_cache (
    cache_key      TEXT PRIMARY KEY,
    file_sha256    TEXT NOT NULL,
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    response       TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
"""

# Columns added after the 0gv schema. Each is nullable, so no existing row needs a value.
_ADDED_COLUMNS = (
    ("invoices", "file_sha256", "TEXT"),
    ("invoices", "info_request_draft", "TEXT"),
    ("invoices", "info_request_message", "TEXT"),
    ("invoices", "info_request_sent_at", "TEXT"),
    ("run_log", "payload", "TEXT"),
    ("loads", "fuel_surcharge_applicable", "INTEGER DEFAULT 0"),
    ("loads", "fsc_basis", "TEXT"),
    ("loads", "allowed_accessorials", "TEXT NOT NULL DEFAULT '[]'")
)

_CARRIER_COLUMNS = (
    "carrier_id", "name", "ein", "mc_number", "usdot",
    "status", "upload_token", "currency",
)
_LOAD_COLUMNS = (
    "load_id",
    "carrier_id",
    "bol_number",
    "rate_confirmation_id",
    "agreed_linehaul_usd",
    "fuel_surcharge_applicable",
    "fsc_basis",
    "allowed_accessorials",
    "pickup_date",
    "lane",
    "status",
)

_FSC_COLUMNS = ("carrier_id", "pickup_week", "rate_percent")

# (seed key, table, primary key, columns)
_SEED_TABLES = (
    ("carriers", "carriers", "carrier_id", _CARRIER_COLUMNS),
    ("loads", "loads", "load_id", _LOAD_COLUMNS),
)

def seed_fsc_schedules(conn, data):
    """Upsert carrier-specific fuel surcharge rates by carrier and pickup week.

    A schedule without a carrier_id is intentionally ignored: global rates must
    never be treated as a carrier's contractual rate.
    """
    seeded = 0
    for row in data.get("fsc_schedule", []):
        carrier_id = row.get("carrier_id")
        pickup_week = row.get("pickup_week")
        rate_percent = row.get("rate_percent")
        if not carrier_id or not pickup_week or rate_percent is None:
            continue

        conn.execute(
            """
            INSERT INTO fsc_schedules (carrier_id, pickup_week, rate_percent)
            VALUES (?, ?, ?)
            ON CONFLICT(carrier_id, pickup_week)
            DO UPDATE SET rate_percent = excluded.rate_percent
            """,
            (carrier_id, pickup_week, rate_percent),
        )
        seeded += 1
    return seeded


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _add_missing_columns(conn)

def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Idempotent additive migration. Never rewrites, renumbers or deletes a row."""
    for table, column, decl in _ADDED_COLUMNS:
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

def _upsert(conn: sqlite3.Connection, table: str, pk: str,
            columns: tuple[str, ...], row: dict) -> None:
    # Table and column names come from the constants above, never from the seed file.
    placeholders = ", ".join("?" for _ in columns)
    updates = ", ".join(f"{c} = excluded.{c}" for c in columns if c != pk)
    sql = (
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT({pk}) DO UPDATE SET {updates}"
    )
    conn.execute(sql, [row.get(c) for c in columns])

def seed_from_file(conn: sqlite3.Connection, path: Path | str) -> dict:
    """Upsert carriers, loads and fsc rows. Top-level keys starting with '_' are skipped."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    counts = {}
    for seed_key, table, pk, columns in _SEED_TABLES:
        rows = data.get(seed_key, [])    
        for row in rows:
            if isinstance(row.get("allowed_accessorials"), list):
                row = {**row,"allowed_accessorials": json.dumps(row["allowed_accessorials"])}
            _upsert(conn, table, pk, columns, row)
        counts[seed_key] = len(rows)
    counts["fsc_schedule"] = seed_fsc_schedules(conn, data)
    return counts

def _count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

if __name__ == "__main__":
    db_path = database_path()
    conn = connect()
    try:
        init_schema(conn)
        seed_from_file(conn, SEED_PATH)
        conn.commit()
        print(
            f"Database ready: {db_path.name}; "
            f"carriers={_count(conn, 'carriers')} "
            f"loads={_count(conn, 'loads')} "
            f"fsc={_count(conn, 'fsc_schedules')}"
        )
    finally:
        conn.close()
