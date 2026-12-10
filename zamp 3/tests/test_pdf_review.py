"""Fixture-stripped review copy tests. Demo PDFs are copied into tmp_path first, so no copy is ever
written into the repo root. The endpoint tests use fresh_db, so copies land in the test data dir."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import pdf_review
from app.extract import FIXTURE_MARKER, read_pdf, strip_fixture_lines
from tests.pdfgen import make_pdf

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_PAGES = 10
DEMO = ["01_accept_meridian.pdf", "02_reject_northstar.pdf", "03_review_blueridge.pdf"]
SEED = json.loads((REPO_ROOT / "seed" / "seed.json").read_text(encoding="utf-8"))
TOKEN = {c["carrier_id"]: c["upload_token"] for c in SEED["carriers"]}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_demo(tmp_path: Path, name: str) -> Path:
    target = tmp_path / name
    target.write_bytes((REPO_ROOT / name).read_bytes())
    return target


def _marker_and_commentary(text: str) -> tuple[str, str]:
    lines = text.split("\n")
    index = next(i for i, line in enumerate(lines) if FIXTURE_MARKER in line)
    return lines[index], lines[index + 1]


@pytest.mark.parametrize("name", DEMO)
def test_copy_has_no_marker_or_commentary_and_keeps_other_lines(tmp_path, name):
    source = _copy_demo(tmp_path, name)
    original_text, error = read_pdf(source, MAX_PAGES)
    assert error is None and FIXTURE_MARKER in original_text
    marker, commentary = _marker_and_commentary(original_text)

    served = pdf_review.served_pdf(source, MAX_PAGES)
    assert served is not None and served != source
    assert served.name == source.stem + ".review.pdf"

    copy_text, copy_error = read_pdf(served, MAX_PAGES)
    assert copy_error is None
    assert FIXTURE_MARKER not in copy_text
    assert commentary not in copy_text.split("\n")
    assert strip_fixture_lines(original_text) == strip_fixture_lines(copy_text)
    assert marker not in copy_text


@pytest.mark.parametrize("name", DEMO)
def test_original_file_is_byte_identical_after_serving(tmp_path, name):
    source = _copy_demo(tmp_path, name)
    before = _sha(source)
    pdf_review.served_pdf(source, MAX_PAGES)
    assert _sha(source) == before


def test_pdf_without_marker_is_served_as_original_with_no_copy(tmp_path):
    source = tmp_path / "plain.pdf"
    source.write_bytes(make_pdf(["Plain invoice without a fixture line", "Total $10.00"]))
    assert pdf_review.served_pdf(source, MAX_PAGES) == source
    assert not (tmp_path / "plain.review.pdf").exists()


def test_pdf_with_no_text_is_served_as_original(tmp_path):
    source = tmp_path / "blank.pdf"
    from tests.pdfgen import blank_pdf

    source.write_bytes(blank_pdf())
    assert pdf_review.served_pdf(source, MAX_PAGES) == source


def test_missing_pypdf_returns_none_and_writes_nothing(tmp_path, monkeypatch):
    source = _copy_demo(tmp_path, "01_accept_meridian.pdf")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    assert pdf_review.served_pdf(source, MAX_PAGES) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["01_accept_meridian.pdf"]


def test_failed_verification_serves_nothing_and_leaves_no_file(tmp_path, monkeypatch):
    source = _copy_demo(tmp_path, "02_reject_northstar.pdf")
    real_read = pdf_review.read_pdf

    def read_copy_as_still_marked(path, max_pages):
        text, error = real_read(path, max_pages)
        if Path(path) == source:
            return text, error
        return FIXTURE_MARKER + "\nleftover line", None

    monkeypatch.setattr(pdf_review, "read_pdf", read_copy_as_still_marked)
    assert pdf_review.served_pdf(source, MAX_PAGES) is None
    assert sorted(p.name for p in tmp_path.iterdir()) == ["02_reject_northstar.pdf"]


def test_unreadable_source_returns_none(tmp_path):
    source = tmp_path / "broken.pdf"
    source.write_bytes(b"%PDF-1.4 not really")
    assert pdf_review.served_pdf(source, MAX_PAGES) is None


# ---------------------------------------------------------------- endpoint

@pytest.fixture
def client(fresh_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _upload_and_run(client, carrier_id: str, filename: str) -> str:
    data = (REPO_ROOT / filename).read_bytes()
    up = client.post(f"/api/upload/{TOKEN[carrier_id]}", files={"file": (filename, data, "application/pdf")})
    assert up.status_code == 200, up.text
    doc_id = up.json()["doc_id"]
    assert client.post(f"/api/run/{doc_id}").status_code == 202
    return doc_id


def _stored_path(client, doc_id: str) -> Path:
    from app.pipeline import pdf_path
    from app.db import connect

    conn = connect()
    try:
        return pdf_path(conn, doc_id)
    finally:
        conn.close()


def test_pdf_route_serves_copy_without_marker_and_original_is_unchanged(client, tmp_path):
    doc_id = _upload_and_run(client, "CAR-MFC", "01_accept_meridian.pdf")
    stored = _stored_path(client, doc_id)
    before = _sha(stored)

    response = client.get(f"/api/invoices/{doc_id}/pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["x-content-type-options"] == "nosniff"

    served_file = tmp_path / "served.pdf"
    served_file.write_bytes(response.content)
    text, error = read_pdf(served_file, MAX_PAGES)
    assert error is None
    assert FIXTURE_MARKER not in text
    assert "Exact match to rate confirmation RC-20481." not in text.split("\n")
    assert _sha(stored) == before


def test_pdf_route_returns_503_when_pypdf_is_missing(client, monkeypatch):
    doc_id = _upload_and_run(client, "CAR-BRT", "03_review_blueridge.pdf")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    response = client.get(f"/api/invoices/{doc_id}/pdf")
    assert response.status_code == 503
    assert response.json() == {
        "detail": "The PDF preview is not available right now. The extracted fields are still shown.",
    }
    assert "%PDF" not in response.text
