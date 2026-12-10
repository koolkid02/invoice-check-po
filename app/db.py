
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
    email TEXT,
    currency     TEXT NOT NULL DEFAULT 'USD'
);
CREATE TABLE IF NOT EXISTS purchase_orders (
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


_ADDED_COLUMNS = (
    ("invoices", "file_sha256", "TEXT"),
    ("invoices", "info_request_draft", "TEXT"),
    ("invoices", "info_request_message", "TEXT"),
    ("invoices", "info_request_sent_at", "TEXT"),
    ("run_log", "payload", "TEXT"),
    ("purchase_orders", "fuel_surcharge_applicable", "INTEGER DEFAULT 0"),
    ("purchase_orders", "fsc_basis", "TEXT"),
    ("purchase_orders", "allowed_accessorials", "TEXT NOT NULL DEFAULT '[]'"),
    ("carriers", "email", "TEXT"),
)

_CARRIER_COLUMNS = (
    "carrier_id", "name", "ein", "mc_number", "usdot",
    "status", "upload_token", "email", "currency",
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


# (seed key, destination table, primary key, columns)
# The existing "loads" key in seed.json now populates purchase_orders.
_SEED_TABLES = (
    ("carriers", "carriers", "carrier_id", _CARRIER_COLUMNS),
    ("loads", "purchase_orders", "load_id", _LOAD_COLUMNS),
)


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(path),
        check_same_thread=False,
        timeout=5,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create schema and safely migrate existing databases."""
    # Create carriers and other tables first.
    conn.executescript(SCHEMA)

    # Add columns before copying legacy rows.
    _add_missing_columns(conn)

    # Migrate old loads records without deleting the original table.
    _migrate_loads_to_purchase_orders(conn)


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Idempotent additive migration."""
    for table, column, decl in _ADDED_COLUMNS:
        existing = {
            row[1]
            for row in conn.execute(f"PRAGMA table_info({table})")
        }
        if column not in existing:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {decl}"
            )


def _migrate_loads_to_purchase_orders(
    conn: sqlite3.Connection,
) -> None:
    """Copy existing loads into purchase_orders, preserving all records."""
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }

    if "loads" not in tables:
        return

    source_columns = {
        row[1]
        for row in conn.execute("PRAGMA table_info(loads)")
    }

    target_columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info(purchase_orders)"
        )
    }

    common_columns = [
        column
        for column in _LOAD_COLUMNS
        if column in source_columns and column in target_columns
    ]

    if not common_columns:
        return

    columns_sql = ", ".join(common_columns)

    conn.execute(
        f"""
        INSERT OR IGNORE INTO purchase_orders ({columns_sql})
        SELECT {columns_sql}
        FROM loads
        """
    )


def _upsert(
    conn: sqlite3.Connection,
    table: str,
    pk: str,
    columns: tuple[str, ...],
    row: dict,
) -> None:
    # Table and column names come from constants, never from seed input.
    placeholders = ", ".join("?" for _ in columns)
    updates = ", ".join(
        f"{column} = excluded.{column}"
        for column in columns
        if column != pk
    )

    sql = (
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({placeholders}) "
        f"ON CONFLICT({pk}) DO UPDATE SET {updates}"
    )

    conn.execute(sql, [row.get(column) for column in columns])


def seed_fsc_schedules(
    conn: sqlite3.Connection,
    data: dict,
) -> int:
    """Upsert carrier-specific fuel surcharge rates."""
    seeded = 0

    for row in data.get("fsc_schedule", []):
        carrier_id = row.get("carrier_id")
        pickup_week = row.get("pickup_week")
        rate_percent = row.get("rate_percent")

        if not carrier_id or not pickup_week or rate_percent is None:
            continue

        conn.execute(
            """
            INSERT INTO fsc_schedules (
                carrier_id, pickup_week, rate_percent
            )
            VALUES (?, ?, ?)
            ON CONFLICT(carrier_id, pickup_week)
            DO UPDATE SET rate_percent = excluded.rate_percent
            """,
            (carrier_id, pickup_week, rate_percent),
        )
        seeded += 1

    return seeded


def seed_from_file(
    conn: sqlite3.Connection,
    path: Path | str,
) -> dict:
    """Populate normalized database tables from the bootstrap JSON."""
    data = json.loads(
        Path(path).read_text(encoding="utf-8")
    )

    counts = {}

    for seed_key, table, pk, columns in _SEED_TABLES:
        rows = data.get(seed_key, [])

        for row in rows:
            if isinstance(row.get("allowed_accessorials"), list):
                row = {
                    **row,
                    "allowed_accessorials": json.dumps(
                        row["allowed_accessorials"]
                    ),
                }

            _upsert(conn, table, pk, columns, row)

        counts[
            "purchase_orders" if seed_key == "loads" else seed_key
        ] = len(rows)

    counts["fsc_schedules"] = seed_fsc_schedules(conn, data)

    return counts


def _count(conn: sqlite3.Connection, table: str) -> int:
    return conn.execute(
        f"SELECT COUNT(*) FROM {table}"
    ).fetchone()[0]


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
            f"purchase_orders={_count(conn, 'purchase_orders')} "
            f"fsc={_count(conn, 'fsc_schedules')}"
        )
    finally:
        conn.close()
