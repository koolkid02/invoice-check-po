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

        other_carrier = conn.execute(
            "SELECT rate_percent FROM fsc_schedules WHERE carrier_id = ? AND pickup_week = ?",
            ("CAR-NLT", "2026-11-30"),
        ).fetchone()

        assert other_carrier is not None
        assert tuple(other_carrier) == (32,)
    finally:
        conn.close()
