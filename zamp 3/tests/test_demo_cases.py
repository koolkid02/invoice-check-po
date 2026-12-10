"""End-to-end HTTP tests: the three demo PDFs, edge samples, upload rules, status isolation,
decision rules and the dashboard. Uses the fresh_db fixture for every test."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import database_path, load_thresholds
from app.extract import FIXTURE_MARKER, read_pdf, strip_fixture_lines

REPO_ROOT = Path(__file__).resolve().parents[1]
SEED = json.loads((REPO_ROOT / "seed" / "seed.json").read_text(encoding="utf-8"))
TOKEN = {carrier["carrier_id"]: carrier["upload_token"] for carrier in SEED["carriers"]}
EDGE_DIR = REPO_ROOT / "samples" / "edge"

DEMO_CASES = [
    ("01_accept_meridian.pdf", "CAR-MFC", "approve"),
    ("02_reject_northstar.pdf", "CAR-NLT", "reject"),
    ("03_review_blueridge.pdf", "CAR-BRT", "review"),
]


@pytest.fixture
def client(fresh_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _pdf_bytes(path: Path) -> bytes:
    return path.read_bytes()


def _upload(client, token, data: bytes, name: str = "invoice.pdf"):
    return client.post(
        f"/api/upload/{token}",
        files={"file": (name, data, "application/pdf")},
    )


def _upload_ok(client, token, source: Path | bytes, name: str = "invoice.pdf") -> str:
    if isinstance(source, Path):
        data, name = _pdf_bytes(source), source.name
    else:
        data = source
    response = _upload(client, token, data, name)
    assert response.status_code == 200, response.text
    return response.json()["doc_id"]


def _run(client, doc_id: str) -> dict:
    response = client.post(f"/api/run/{doc_id}")
    assert response.status_code == 202, response.text
    assert response.json() == {"status": "started"}
    return response.json()


def _status(client, token, doc_id) -> dict:
    response = client.get(f"/api/upload/{token}/status/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _detail(client, doc_id) -> dict:
    response = client.get(f"/api/invoices/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _stage(stages: list[dict], stage_name: str) -> dict:
    return next(s for s in stages if s["stage"] == stage_name)


def _checks_by_id(detail: dict) -> dict:
    return {check["id"]: check for check in detail["checks"]}


# ---------------------------------------------------------------- demo outcomes

@pytest.mark.parametrize("filename,carrier_id,expected", DEMO_CASES)
def test_demo_pdf_outcome_through_http(client, filename, carrier_id, expected):
    token = TOKEN[carrier_id]
    doc_id = _upload_ok(client, token, REPO_ROOT / filename)
    _run(client, doc_id)

    status = _status(client, token, doc_id)
    assert status["finished"] is True
    assert status["agent_outcome"] == expected

    detail = _detail(client, doc_id)
    # D-06: a review outcome with a trigger (Load ID and BOL missing) ends needs_info.
    expected_final = {
        "01_accept_meridian.pdf": "pending",
        "02_reject_northstar.pdf": "pending",
        "03_review_blueridge.pdf": "needs_info",
    }[filename]
    assert detail["final_status"] == expected_final
    assert detail["agent_outcome"] == expected


@pytest.mark.parametrize("filename,carrier_id,expected", DEMO_CASES)
def test_fixture_line_never_appears_in_output(client, filename, carrier_id, expected):
    raw_text, error = read_pdf(REPO_ROOT / filename, load_thresholds()["max_pages"])
    assert error is None and FIXTURE_MARKER in raw_text
    lines = raw_text.split("\n")
    marker_index = next(i for i, line in enumerate(lines) if FIXTURE_MARKER in line)
    commentary = lines[marker_index + 1]
    assert commentary not in strip_fixture_lines(raw_text).split("\n")

    token = TOKEN[carrier_id]
    doc_id = _upload_ok(client, token, REPO_ROOT / filename)
    _run(client, doc_id)

    detail = _detail(client, doc_id)
    stored_text = json.dumps(detail["extracted"]) + json.dumps(detail["stages"]) + json.dumps(detail["checks"])
    assert FIXTURE_MARKER not in stored_text
    assert commentary not in stored_text
    assert FIXTURE_MARKER not in json.dumps(_status(client, token, doc_id))


def test_demo_01_checks_are_all_pass(client):
    token = TOKEN["CAR-MFC"]
    doc_id = _upload_ok(client, token, REPO_ROOT / "01_accept_meridian.pdf")
    _run(client, doc_id)
    checks = _checks_by_id(_detail(client, doc_id))
    assert set(checks) == {"C1", "C2", "C3", "C4", "C6", "C7", "C8", "C9"}
    assert all(c["result"] == "pass" for c in checks.values())


# ---------------------------------------------------------------- duplicate

def test_reupload_of_01_is_rejected_by_c4(client):
    token = TOKEN["CAR-MFC"]
    pdf = REPO_ROOT / "01_accept_meridian.pdf"

    first = _upload_ok(client, token, pdf)
    _run(client, first)
    assert _status(client, token, first)["agent_outcome"] == "approve"

    second = _upload_ok(client, token, pdf)
    _run(client, second)
    status = _status(client, token, second)
    assert status["agent_outcome"] == "reject"
    c4 = _stage(status["stages"], "C4")
    assert c4["result"] == "reject"
    assert "already billed" in c4["detail"]


# ---------------------------------------------------------------- edge samples

def test_over_limit_sample_04_only_c9_fails(client):
    token = TOKEN["CAR-MFC"]
    doc_id = _upload_ok(client, token, EDGE_DIR / "04_edge_over_limit.pdf")
    _run(client, doc_id)

    status = _status(client, token, doc_id)
    assert status["agent_outcome"] == "review"
    checks = _checks_by_id(_detail(client, doc_id))
    assert checks["C6"]["result"] == "pass"
    assert checks["C7"]["result"] == "pass"
    assert checks["C8"]["result"] == "pass"
    assert checks["C9"]["result"] == "review"
    non_pass = [cid for cid, c in checks.items() if c["result"] != "pass"]
    assert non_pass == ["C9"]


def test_blank_sample_05_gives_review_with_failed_extract(client):
    token = TOKEN["CAR-MFC"]
    doc_id = _upload_ok(client, token, EDGE_DIR / "05_edge_unreadable_blank.pdf")
    _run(client, doc_id)

    status = _status(client, token, doc_id)
    assert status["agent_outcome"] == "review"
    assert _stage(status["stages"], "extract")["status"] == "failed"
    for stage in status["stages"]:
        if stage["stage"] not in ("ingest", "extract", "recommend"):
            assert stage["status"] == "skipped", stage
    assert _stage(status["stages"], "recommend")["result"] == "review"


def test_not_an_invoice_sample_06_gives_review_with_c1_review(client):
    token = TOKEN["CAR-BRT"]
    doc_id = _upload_ok(client, token, EDGE_DIR / "06_edge_not_an_invoice.pdf")
    _run(client, doc_id)

    status = _status(client, token, doc_id)
    assert status["agent_outcome"] == "review"
    assert _stage(status["stages"], "C1")["result"] == "review"


def test_corrupt_pdf_gives_review_without_error(client):
    token = TOKEN["CAR-MFC"]
    doc_id = _upload_ok(client, token, b"%PDF-1.4 not really a pdf", "corrupt.pdf")
    _run(client, doc_id)

    status = _status(client, token, doc_id)
    assert status["agent_outcome"] == "review"
    assert _stage(status["stages"], "extract")["status"] == "failed"
    # D-06: an unreadable PDF is a needs_info trigger.
    assert _detail(client, doc_id)["final_status"] == "needs_info"


# ---------------------------------------------------------------- upload rules

def test_txt_body_returns_415(client):
    response = _upload(client, TOKEN["CAR-MFC"], b"hello, this is text", "notes.txt")
    assert response.status_code == 415
    assert response.json() == {"detail": "That file isn't a PDF. Please choose a PDF of your invoice."}


def test_unknown_token_returns_404(client):
    response = _upload(client, "no-such-token", _pdf_bytes(REPO_ROOT / "01_accept_meridian.pdf"))
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def test_upload_one_byte_over_limit_returns_413(client):
    limit = load_thresholds()["max_upload_bytes"]
    data = b"%PDF-" + b"0" * (limit + 1 - 5)
    assert len(data) == limit + 1
    response = _upload(client, TOKEN["CAR-MFC"], data)
    assert response.status_code == 413
    assert response.json() == {"detail": "That file is over 4 MB. Please send a smaller PDF."}


# ---------------------------------------------------------------- run endpoint

def test_run_unknown_or_invalid_id_returns_404(client):
    assert client.post("/api/run/not-a-uuid").status_code == 404
    assert client.post("/api/run/00000000-0000-4000-8000-000000000000").status_code == 404


def test_second_run_call_changes_nothing(client):
    token = TOKEN["CAR-BRT"]
    doc_id = _upload_ok(client, token, REPO_ROOT / "03_review_blueridge.pdf")
    _run(client, doc_id)
    before = _status(client, token, doc_id)
    _run(client, doc_id)
    after = _status(client, token, doc_id)
    assert before == after


# ---------------------------------------------------------------- status isolation

def test_status_with_another_carriers_token_returns_404(client):
    doc_id = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    _run(client, doc_id)
    response = client.get(f"/api/upload/{TOKEN['CAR-NLT']}/status/{doc_id}")
    assert response.status_code == 404
    assert response.json() == {"detail": "Not found"}


def test_carrier_invoice_list_only_shows_that_carriers_invoices(client):
    mfc = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    nlt = _upload_ok(client, TOKEN["CAR-NLT"], REPO_ROOT / "02_reject_northstar.pdf")
    _run(client, mfc)
    _run(client, nlt)

    rows = client.get(f"/api/upload/{TOKEN['CAR-MFC']}/invoices").json()
    assert [row["doc_id"] for row in rows] == [mfc]
    assert client.get("/api/upload/unknown-token/invoices").status_code == 404


# ---------------------------------------------------------------- decision rules

def test_override_without_reason_is_400_and_with_reason_is_200(client):
    token = TOKEN["CAR-BRT"]
    doc_id = _upload_ok(client, token, REPO_ROOT / "03_review_blueridge.pdf")
    _run(client, doc_id)

    no_reason = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "approve"})
    assert no_reason.status_code == 400
    assert no_reason.json() == {"detail": "Please write a reason for overriding the recommendation."}

    blank_reason = client.post(
        f"/api/invoices/{doc_id}/decision", json={"decision": "approve", "reason": "   "}
    )
    assert blank_reason.status_code == 400

    with_reason = client.post(
        f"/api/invoices/{doc_id}/decision",
        json={"decision": "approve", "reason": "Checked the rate confirmation by hand."},
    )
    assert with_reason.status_code == 200
    body = with_reason.json()
    assert body["final_status"] == "approved"
    assert body["reviewer_note"] == "Checked the rate confirmation by hand."


def test_second_decision_is_409(client):
    token = TOKEN["CAR-BRT"]
    doc_id = _upload_ok(client, token, REPO_ROOT / "03_review_blueridge.pdf")
    _run(client, doc_id)
    client.post(
        f"/api/invoices/{doc_id}/decision",
        json={"decision": "reject", "reason": "Wrong lane on the paperwork."},
    )
    second = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "approve", "reason": "x"})
    assert second.status_code == 409


def test_decision_before_run_finishes_is_409(client):
    doc_id = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    response = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "approve"})
    assert response.status_code == 409


def test_approving_clean_approve_without_reason_is_200(client):
    token = TOKEN["CAR-MFC"]
    doc_id = _upload_ok(client, token, REPO_ROOT / "01_accept_meridian.pdf")
    _run(client, doc_id)
    response = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "approve"})
    assert response.status_code == 200
    assert response.json()["final_status"] == "approved"


def test_reviewer_payload_has_no_file_path(client):
    doc_id = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    _run(client, doc_id)
    detail = _detail(client, doc_id)
    assert "file_path" not in detail
    assert detail["has_pdf"] is True
    pdf = client.get(f"/api/invoices/{doc_id}/pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["x-content-type-options"] == "nosniff"


# ---------------------------------------------------------------- dashboard

def test_dashboard_lists_finished_runs(client):
    first = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    second = _upload_ok(client, TOKEN["CAR-NLT"], REPO_ROOT / "02_reject_northstar.pdf")
    _run(client, first)
    _run(client, second)

    rows = {row["id"]: row for row in client.get("/api/invoices").json()}
    assert rows[first]["run_state"] == "finished"
    assert rows[first]["agent_outcome"] == "approve"
    assert rows[first]["final_status"] == "pending"
    assert rows[second]["run_state"] == "finished"
    assert rows[second]["agent_outcome"] == "reject"
    assert "11.0%" in rows[second]["headline"]


def test_dashboard_shows_waiting_run_before_run_is_started(client):
    doc_id = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    row = next(r for r in client.get("/api/invoices").json() if r["id"] == doc_id)
    assert row["run_state"] == "received"
    assert row["headline"] == "Waiting for the first check"


# ---------------------------------------------------------------- configuration

def test_non_sqlite_database_url_is_refused_without_echoing_it(monkeypatch):
    secret_url = "postgresql://reviewer:hunter2@db.example.invalid/prod"
    monkeypatch.setenv("DATABASE_URL", secret_url)
    with pytest.raises(RuntimeError) as excinfo:
        database_path()
    message = str(excinfo.value)
    assert message == "DATABASE_URL must be a sqlite:/// URL in this build"
    assert "hunter2" not in message and "postgresql" not in message


def _split_invoice_pdf(invoice_no: str, linehaul: str, fuel: str) -> bytes:
    from tests.pdfgen import make_pdf

    from decimal import Decimal

    total = f"{Decimal(linehaul.replace(',', '')) + Decimal(fuel.replace(',', '')):.2f}"
    return make_pdf([
        "Meridian Freight Carriers LLC",
        "FREIGHT INVOICE",
        f"Invoice Number: {invoice_no}",
        "Invoice Date: December 10, 2026",
        "EIN: 84-7319264",
        "Load ID: LD-20481 BOL: BOL-20481",
        f"Linehaul ${linehaul}",
        f"Fuel surcharge (32.0%) ${fuel}",
        "Detention $0.00",
        "Other accessorials $0.00",
        f"Invoice total ${total}",
    ])


def test_split_invoices_are_checked_cumulatively(client):
    token = TOKEN["CAR-MFC"]
    first = _upload_ok(client, token, _split_invoice_pdf("MFC-SPLIT-01", "1,500.00", "480.00"))
    _run(client, first)
    first_checks = _checks_by_id(_detail(client, first))
    assert first_checks["C6"]["result"] == "pass"
    assert "$900.00 remains" in first_checks["C6"]["detail"]

    # The demo schedule is carrier-specific; the reviewer approves the first split
    # after checking the commercial terms and the applicable FSC rate.
    approved = client.post(
        f"/api/invoices/{first}/decision",
        json={"decision": "approve", "reason": "Verified split billing against the rate confirmation."},
    )
    assert approved.status_code == 200

    second = _upload_ok(client, token, _split_invoice_pdf("MFC-SPLIT-02", "900.00", "288.00"))
    _run(client, second)
    second_checks = _checks_by_id(_detail(client, second))
    assert second_checks["C6"]["result"] == "pass"
    assert "$2,400.00" in second_checks["C6"]["detail"]
    assert second_checks["C7"]["result"] == "pass"


def test_missing_carrier_specific_fsc_schedule_still_requires_review(client):
    from app.db import connect

    conn = connect()
    try:
        conn.execute(
            "DELETE FROM fsc_schedules WHERE carrier_id = ? AND pickup_week = ?",
            ("CAR-MFC", "2026-11-30"),
        )
        conn.commit()
    finally:
        conn.close()

    doc_id = _upload_ok(client, TOKEN["CAR-MFC"], REPO_ROOT / "01_accept_meridian.pdf")
    _run(client, doc_id)
    checks = _checks_by_id(_detail(client, doc_id))
    assert checks["C7"]["result"] == "review"
    assert "schedule rate was found" in checks["C7"]["detail"].lower()
