"""Schema upgrade test: a database built with the 0gv schema upgrades in place.

No existing row is lost, rewritten or renumbered, and a second init_schema call succeeds.
"""

from __future__ import annotations

import sqlite3

from app import db as db_module

# The 0gv schema, copied verbatim (before the AI-reader columns and the llm_cache table).
OLD_SCHEMA = """
CREATE TABLE carriers (
    carrier_id   TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    ein          TEXT,
    mc_number    TEXT,
    usdot        TEXT,
    status       TEXT NOT NULL,
    upload_token TEXT UNIQUE,
    currency     TEXT NOT NULL DEFAULT 'USD'
);
CREATE TABLE loads (
    load_id              TEXT PRIMARY KEY,
    carrier_id           TEXT NOT NULL REFERENCES carriers(carrier_id),
    bol_number           TEXT,
    rate_confirmation_id TEXT,
    agreed_linehaul_usd  TEXT,
    pickup_date          TEXT,
    lane                 TEXT,
    status               TEXT
);
CREATE TABLE fsc_schedule (
    pickup_week  TEXT PRIMARY KEY,
    rate_percent TEXT NOT NULL
);
CREATE TABLE invoices (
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
CREATE TABLE run_log (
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
"""

OLD_STAGES = [
    (1, "ingest", "Upload received"),
    (2, "extract", "Read the PDF"),
    (3, "C1", "Required fields found"),
    (4, "C2", "Carrier on the approved list"),
    (5, "C3", "Match load to carrier"),
    (6, "C4", "Not billed before"),
    (7, "C6", "Linehaul matches rate confirmation"),
    (8, "C7", "Fuel surcharge matches schedule"),
    (9, "C8", "Subtotal plus fuel equals total"),
    (10, "C9", "Under approval limit"),
    (11, "recommend", "Recommendation"),
]
INVOICE_ID = "11111111-2222-4333-8444-555555555555"


def _build_old_database(path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(OLD_SCHEMA)
    conn.execute(
        "INSERT INTO carriers VALUES ('CAR-MFC', 'Meridian Freight Carriers LLC', '84-7319264', "
        "'MC-482916', '3847291', 'active', 'tok-mfc', 'USD')"
    )
    conn.execute(
        "INSERT INTO invoices (id, carrier_id, file_path, file_name, invoice_no, invoice_date, "
        "load_id, bol_number, linehaul_usd, fuel_usd, accessorials_usd, total_usd, extracted, "
        "checks, agent_outcome, final_status, reviewer_note, created_at) VALUES "
        "(?, 'CAR-MFC', '/data/uploads/old.pdf', 'old.pdf', 'MFC-2026-1184', '2026-12-02', "
        "'LD-20481', 'BOL-20481', '2400.00', '768.00', '0.00', '3168.00', '{\"a\": 1}', '[]', "
        "'approve', 'approved', 'checked by hand', '2026-12-10T00:00:00+00:00')",
        (INVOICE_ID,),
    )
    for seq, stage, label in OLD_STAGES:
        conn.execute(
            "INSERT INTO run_log (invoice_id, seq, stage, label, status, result, detail, updated_at) "
            "VALUES (?, ?, ?, ?, 'done', 'pass', ?, '2026-12-10T00:00:00+00:00')",
            (INVOICE_ID, seq, stage, label, f"old detail {seq}"),
        )
    conn.commit()
    conn.close()


def _snapshot(conn: sqlite3.Connection) -> tuple:
    invoices = conn.execute(
        "SELECT id, carrier_id, file_path, file_name, invoice_no, invoice_date, load_id, bol_number, "
        "linehaul_usd, fuel_usd, accessorials_usd, total_usd, extracted, checks, agent_outcome, "
        "final_status, reviewer_note, created_at FROM invoices ORDER BY id"
    ).fetchall()
    run_log = conn.execute(
        "SELECT invoice_id, seq, stage, label, status, result, detail, updated_at FROM run_log "
        "ORDER BY seq"
    ).fetchall()
    return [tuple(r) for r in invoices], [tuple(r) for r in run_log]


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_old_schema_upgrades_in_place_without_losing_rows(tmp_path):
    path = tmp_path / "old.db"
    _build_old_database(path)

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    before = _snapshot(conn)
    conn.close()

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    db_module.init_schema(conn)
    conn.commit()

    assert {"file_sha256", "info_request_draft", "info_request_message", "info_request_sent_at"} <= _columns(conn, "invoices")
    assert "payload" in _columns(conn, "run_log")
    assert "llm_cache" in _tables(conn)

    after_invoices, after_run_log = _snapshot(conn)
    before_invoices, before_run_log = before
    assert after_invoices == before_invoices
    assert after_run_log == before_run_log
    assert len(after_run_log) == 11
    payloads = conn.execute("SELECT payload FROM run_log").fetchall()
    assert all(row[0] is None for row in payloads)
    file_sha = conn.execute("SELECT file_sha256 FROM invoices WHERE id = ?", (INVOICE_ID,)).fetchone()[0]
    assert file_sha is None  # rows from before the change keep NULL until they are next run
    conn.close()


def test_second_init_schema_call_succeeds_and_changes_nothing(tmp_path):
    path = tmp_path / "old.db"
    _build_old_database(path)

    conn = sqlite3.connect(str(path))
    db_module.init_schema(conn)
    conn.commit()
    first = _snapshot(conn)
    db_module.init_schema(conn)
    conn.commit()
    assert _snapshot(conn) == first
    conn.close()


def test_fresh_database_gets_every_column_and_table(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "fresh.db"))
    db_module.init_schema(conn)
    conn.commit()
    assert {"file_sha256", "info_request_draft", "info_request_message", "info_request_sent_at"} <= _columns(conn, "invoices")
    assert "payload" in _columns(conn, "run_log")
    assert {
    "llm_cache",
    "carriers",
    "purchase_orders",
    "invoices",
    "run_log",
    "fsc_schedules",
} <= _tables(conn)
    conn.close()
