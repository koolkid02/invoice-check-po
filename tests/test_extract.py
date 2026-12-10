"""Extraction tests against the three demo PDFs in the repo root, and the seed counts."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import db as db_module
from app.config import load_thresholds
from app.extract import FIXTURE_MARKER, parse_fields, read_pdf, strip_fixture_lines
from app import extract
REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_PDFS = {
    "01": REPO_ROOT / "01_accept_meridian.pdf",
    "02": REPO_ROOT / "02_reject_northstar.pdf",
    "03": REPO_ROOT / "03_review_blueridge.pdf",
}


def _commentary_line(raw_text: str) -> str:
    """Return the single line printed directly under the fixture marker line."""
    lines = raw_text.split("\n")
    index = next(i for i, line in enumerate(lines) if FIXTURE_MARKER in line)
    return lines[index + 1]


@pytest.fixture(scope="module")
def raw_texts():
    max_pages = load_thresholds()["max_pages"]
    out = {}
    for key, path in DEMO_PDFS.items():
        text, error = read_pdf(path, max_pages)
        out[key] = (text, error)
    return out


@pytest.mark.parametrize("key", ["01", "02", "03"])
def test_demo_pdf_reads_without_error(raw_texts, key):
    text, error = raw_texts[key]
    assert error is None
    assert text.strip()


@pytest.mark.parametrize("key", ["01", "02", "03"])
def test_fixture_line_present_in_raw_text_and_removed_after_strip(raw_texts, key):
    raw, _ = raw_texts[key]
    assert FIXTURE_MARKER in raw
    commentary = _commentary_line(raw)
    stripped = strip_fixture_lines(raw)
    assert FIXTURE_MARKER not in stripped
    assert commentary not in stripped.split("\n")


def test_fields_01_accept_meridian(raw_texts):
    fields = parse_fields(strip_fixture_lines(raw_texts["01"][0]))
    assert fields["carrier_name"] == "Meridian Freight Carriers LLC"
    assert fields["ein"] == "84-7319264"
    assert fields["invoice_no"] == "MFC-2026-1184"
    assert fields["invoice_date"] == "2026-12-02"
    assert fields["load_id"] == "LD-20481"
    assert fields["bol_number"] == "BOL-20481"
    assert fields["linehaul_usd"] == "2400.00"
    assert fields["fuel_usd"] == "768.00"
    assert fields["detention_usd"] == "0.00"
    assert fields["other_accessorials_usd"] == "0.00"
    assert fields["total_usd"] == "3168.00"


def test_fields_02_reject_northstar(raw_texts):
    fields = parse_fields(strip_fixture_lines(raw_texts["02"][0]))
    assert fields["carrier_name"] == "Northstar Logistics & Transport Inc."
    assert fields["ein"] == "36-9182745"
    assert fields["invoice_no"] == "NLT-2026-0772"
    assert fields["invoice_date"] == "2026-12-04"
    assert fields["load_id"] == "LD-30917"
    assert fields["bol_number"] == "BOL-30917"
    assert fields["linehaul_usd"] == "4440.00"
    assert fields["fuel_usd"] == "1420.80"
    assert fields["total_usd"] == "5860.80"


def test_fields_03_review_blueridge_has_no_load_or_bol(raw_texts):
    fields = parse_fields(strip_fixture_lines(raw_texts["03"][0]))
    assert fields["carrier_name"] == "Blue Ridge Transport Services LLC"
    assert fields["ein"] == "91-6248173"
    assert fields["invoice_no"] == "BRT-2026-0416"
    assert fields["invoice_date"] == "2026-12-06"
    assert fields["load_id"] is None
    assert fields["bol_number"] is None
    assert fields["lane"] == "Atlanta, GA to Nashville, TN"
    assert fields["service_date"] == "2026-12-05"
    assert fields["linehaul_usd"] == "1850.00"
    assert fields["fuel_usd"] == "592.00"
    assert fields["total_usd"] == "2442.00"


def test_parse_money_strips_dollar_and_commas():
    from decimal import Decimal

    from app.extract import parse_money

    assert parse_money("$6,140.00") == Decimal("6140.00")


def test_fresh_db_seed_counts(fresh_db):
    conn = db_module.connect()
    try:
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("carriers", "purchase_orders", "fsc_schedules")
        }
    finally:
        conn.close()
    assert counts == {"carriers": 3, "purchase_orders": 5, "fsc_schedules": 2}


def test_page_limit_rejects_pdf_before_ocr(monkeypatch, tmp_path):
    class FakePDF:
        pages = [object(), object(), object()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(
        extract.pdfplumber,
        "open",
        lambda path: FakePDF()
    )

    def unexpected_ocr(*args, **kwargs):
        pytest.fail("OCR must not run when page limit is exceeded")

    monkeypatch.setattr(extract, "convert_from_path", unexpected_ocr)

    text, error = read_pdf(tmp_path / "large.pdf", max_pages=2)

    assert text == ""
    assert error == "too_many_pages"
