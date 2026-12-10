"""Carrier-specific FSC schedule seeding and lookup behaviour."""

from __future__ import annotations

from app import db as db_module


def test_seeded_fsc_schedule_is_carrier_and_week_specific(fresh_db):
    conn = db_module.connect()
    try:
        rows = conn.execute(
            "SELECT carrier_id, pickup_week, rate_percent FROM fsc_schedules ORDER BY pickup_week"
        ).fetchall()
        assert [tuple(row) for row in rows] == [
    ("CAR-MFC", "2026-11-30", 32),
    ("CAR-NLT", "2026-11-30", 32),
]
        # Another carrier must not inherit Meridian's contractual schedule.
        other_carrier = conn.execute(
            "SELECT rate_percent FROM fsc_schedules WHERE carrier_id = ? AND pickup_week = ?",
            ("CAR-NLT", "2026-11-30"),
        ).fetchone()
        assert other_carrier is not None
        assert tuple(other_carrier) == (32,)
    finally:
        conn.close()


def test_fsc_schedule_seed_is_idempotent_and_updates_rate(fresh_db, tmp_path):
    conn = db_module.connect()
    try:
        data = {
            "fsc_schedule": [
                {"carrier_id": "CAR-MFC", "pickup_week": "2026-11-30", "rate_percent": "33.0"}
            ]
        }
        db_module.seed_fsc_schedules(conn, data)
        db_module.seed_fsc_schedules(conn, data)
        conn.commit()
        rows = conn.execute(
            "SELECT rate_percent FROM fsc_schedules WHERE carrier_id = ? AND pickup_week = ?",
            ("CAR-MFC", "2026-11-30"),
        ).fetchall()
        assert len(rows) == 1
        assert str(rows[0][0]) == "33"
    finally:
        conn.close()


def test_global_fsc_rate_without_carrier_is_not_seeded(fresh_db):
    conn = db_module.connect()
    try:
        before = conn.execute("SELECT COUNT(*) FROM fsc_schedules").fetchone()[0]
        db_module.seed_fsc_schedules(conn, {
            "fsc_schedule": [{"pickup_week": "2026-12-14", "rate_percent": "32.0"}]
        })
        after = conn.execute("SELECT COUNT(*) FROM fsc_schedules").fetchone()[0]
        assert after == before
    finally:
        conn.close()
