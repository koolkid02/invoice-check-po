"""needs_info tests through HTTP, plus draft validation. Uses fresh_db; the AI reader stays off unless a
test turns it on with monkeypatch."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import info_request as ir
from app import llm_extract
from app.config import load_thresholds
from tests.pdfgen import make_pdf

REPO_ROOT = Path(__file__).resolve().parents[1]
SEED = json.loads((REPO_ROOT / "seed" / "seed.json").read_text(encoding="utf-8"))
TOKEN = {c["carrier_id"]: c["upload_token"] for c in SEED["carriers"]}
THRESHOLDS = load_thresholds()

BLUE_RIDGE_AMBIGUOUS = [
    "Blue Ridge Transport Services LLC",
    "FREIGHT INVOICE",
    "Invoice Number: BRT-2026-0500",
    "Invoice Date: December 6, 2026",
    "EIN: 91-6248173",
    "Load ID: LD-41207 BOL: BOL-41388",
    "Linehaul $1,850.00",
    "Fuel surcharge (32.0%) $592.00",
    "Detention $0.00",
    "Other accessorials $0.00",
    "Invoice total $2,442.00",
]


@pytest.fixture
def client(fresh_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _upload_bytes(client, carrier_id: str, data: bytes, name: str = "invoice.pdf") -> str:
    up = client.post(f"/api/upload/{TOKEN[carrier_id]}", files={"file": (name, data, "application/pdf")})
    assert up.status_code == 200, up.text
    return up.json()["doc_id"]


def _run_file(client, carrier_id: str, filename: str) -> str:
    doc_id = _upload_bytes(client, carrier_id, (REPO_ROOT / filename).read_bytes(), filename)
    assert client.post(f"/api/run/{doc_id}").status_code == 202
    return doc_id


def _detail(client, doc_id: str) -> dict:
    response = client.get(f"/api/invoices/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _carrier_view(client, carrier_id: str, doc_id: str) -> dict:
    response = client.get(f"/api/upload/{TOKEN[carrier_id]}/status/{doc_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _send(client, doc_id: str, message: str):
    return client.post(f"/api/invoices/{doc_id}/info-request", json={"message": message})


# ---------------------------------------------------------------- outcomes that end needs_info

def test_03_ends_needs_info_with_template_draft_naming_load_id_and_bol(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    detail = _detail(client, doc_id)
    assert detail["agent_outcome"] == "review"
    assert detail["final_status"] == "needs_info"
    draft = detail["info_request_draft"]
    assert "Load ID" in draft and "BOL" in draft
    assert draft == ir.template_message([{"kind": "missing_fields", "labels": ["Load ID", "BOL"]}])
    assert detail["info_request_message"] is None
    assert detail["info_request_sent_at"] is None


def test_carrier_view_has_no_info_request_before_send(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    view = _carrier_view(client, "CAR-BRT", doc_id)
    assert view["final_status"] == "needs_info"
    assert view["info_request"] is None
    assert "draft" not in json.dumps(view)


@pytest.mark.parametrize("filename,carrier_id,expected", [
    ("04_edge_over_limit.pdf", "CAR-MFC", "pending"),
    ("05_edge_unreadable_blank.pdf", "CAR-MFC", "needs_info"),
    ("06_edge_not_an_invoice.pdf", "CAR-BRT", "needs_info"),
])
def test_edge_samples_end_in_the_expected_final_status(client, filename, carrier_id, expected):
    doc_id = _upload_bytes(client, carrier_id, (REPO_ROOT / "samples" / "edge" / filename).read_bytes(), filename)
    client.post(f"/api/run/{doc_id}")
    assert _detail(client, doc_id)["final_status"] == expected


def test_demo_02_stays_pending(client):
    doc_id = _run_file(client, "CAR-NLT", "02_reject_northstar.pdf")
    detail = _detail(client, doc_id)
    assert detail["agent_outcome"] == "reject"
    assert detail["final_status"] == "pending"


def test_ambiguous_load_gives_review_and_needs_info_with_both_ids(client):
    data = make_pdf(BLUE_RIDGE_AMBIGUOUS)
    doc_id = _upload_bytes(client, "CAR-BRT", data, "ambiguous.pdf")
    client.post(f"/api/run/{doc_id}")
    detail = _detail(client, doc_id)
    checks = {c["id"]: c for c in detail["checks"]}
    assert checks["C3"]["result"] == "review"
    assert detail["agent_outcome"] == "review"
    assert detail["final_status"] == "needs_info"
    assert "LD-41207" in detail["info_request_draft"] and "LD-41388" in detail["info_request_draft"]


# ---------------------------------------------------------------- send

def test_send_shows_the_message_to_the_carrier_only_after_send(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    response = _send(client, doc_id, "Please upload a corrected PDF with the Load ID and BOL.")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["info_request_message"] == "Please upload a corrected PDF with the Load ID and BOL."
    assert body["info_request_sent_at"]

    view = _carrier_view(client, "CAR-BRT", doc_id)
    assert view["info_request"]["message"] == "Please upload a corrected PDF with the Load ID and BOL."
    assert view["info_request"]["sent_at"]


def test_second_send_is_409(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    assert _send(client, doc_id, "First message.").status_code == 200
    second = _send(client, doc_id, "Second message.")
    assert second.status_code == 409
    assert second.json() == {"detail": "The message was already sent to the carrier."}


def test_send_on_01_is_409(client):
    doc_id = _run_file(client, "CAR-MFC", "01_accept_meridian.pdf")
    response = _send(client, doc_id, "Hello.")
    assert response.status_code == 409
    assert response.json() == {"detail": "This invoice does not need more information right now."}


def test_blank_message_is_400(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    response = _send(client, doc_id, "   ")
    assert response.status_code == 400
    assert response.json() == {"detail": "Please write the message to the carrier."}


def test_message_is_truncated_to_1000_characters(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    assert _send(client, doc_id, "x" * 1500).status_code == 200
    stored = _detail(client, doc_id)["info_request_message"]
    assert len(stored) == 1000


def test_send_for_unknown_invoice_is_404(client):
    response = _send(client, "00000000-0000-4000-8000-000000000000", "Hello.")
    assert response.status_code == 404


# ---------------------------------------------------------------- decision on needs_info

def test_reviewer_can_approve_a_needs_info_invoice_with_a_reason(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    response = client.post(
        f"/api/invoices/{doc_id}/decision",
        json={"decision": "approve", "reason": "Load confirmed by phone."},
    )
    assert response.status_code == 200
    assert response.json()["final_status"] == "approved"
    again = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "reject", "reason": "x"})
    assert again.status_code == 409


def test_reviewer_can_reject_a_needs_info_invoice(client):
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    response = client.post(
        f"/api/invoices/{doc_id}/decision",
        json={"decision": "reject", "reason": "Not our load."},
    )
    assert response.status_code == 200
    assert response.json()["final_status"] == "rejected"


# ---------------------------------------------------------------- drafting

def _enable_ai(monkeypatch):
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-key")


def _fake_draft(monkeypatch, reply_message: str | None = None, error: Exception | None = None):
    calls: list[str] = []

    def fake_call_json(prompt, schema, settings, timeout_s):
        calls.append(prompt)
        if error is not None:
            raise error
        return json.dumps({"message": reply_message})

    monkeypatch.setattr(llm_extract, "call_json", fake_call_json)
    return calls


MISSING = [{"kind": "missing_fields", "labels": ["Load ID", "BOL"]}]


def test_draft_that_omits_bol_is_replaced_by_the_template(monkeypatch):
    _enable_ai(monkeypatch)
    _fake_draft(monkeypatch, "Please send the Load ID and a corrected invoice.")
    assert ir.draft_message(MISSING, THRESHOLDS) == ir.template_message(MISSING)


def test_draft_with_a_check_identifier_is_replaced_by_the_template(monkeypatch):
    _enable_ai(monkeypatch)
    _fake_draft(monkeypatch, "Please fix item C6 and send the Load ID and BOL.")
    assert ir.draft_message(MISSING, THRESHOLDS) == ir.template_message(MISSING)


def test_valid_draft_is_used(monkeypatch):
    _enable_ai(monkeypatch)
    text = "Please send the Load ID and BOL for this invoice in a corrected PDF."
    _fake_draft(monkeypatch, text)
    assert ir.draft_message(MISSING, THRESHOLDS) == text


def test_overlong_draft_is_replaced(monkeypatch):
    _enable_ai(monkeypatch)
    _fake_draft(monkeypatch, "Load ID and BOL. " + "a" * 1000)
    assert ir.draft_message(MISSING, THRESHOLDS) == ir.template_message(MISSING)


def test_unavailable_reader_gives_the_template(monkeypatch):
    _enable_ai(monkeypatch)
    _fake_draft(monkeypatch, error=llm_extract.LlmUnavailable("the AI service returned an error"))
    assert ir.draft_message(MISSING, THRESHOLDS) == ir.template_message(MISSING)


def test_disabled_reader_never_calls_the_model(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    calls = _fake_draft(monkeypatch, "Load ID and BOL.")
    assert ir.draft_message(MISSING, THRESHOLDS) == ir.template_message(MISSING)
    assert calls == []


def test_http_run_with_a_bad_draft_stores_the_template(client, monkeypatch):
    _enable_ai(monkeypatch)

    def fake_call_json(prompt, schema, settings, timeout_s):
        if schema is ir.MESSAGE_SCHEMA:
            return json.dumps({"message": "Please fix C6."})
        raise llm_extract.LlmUnavailable("the AI reader is turned off")

    monkeypatch.setattr(llm_extract, "call_json", fake_call_json)
    doc_id = _run_file(client, "CAR-BRT", "03_review_blueridge.pdf")
    draft = _detail(client, doc_id)["info_request_draft"]
    assert draft == ir.template_message(MISSING)


def test_triggers_only_for_review_outcome():
    checks = [{"id": "C1", "result": "review", "detail": "x", "rule": "y"}]
    assert ir.triggers_for(checks, {}, None, [], "reject") == []
    assert ir.triggers_for(checks, {}, None, [], "review") == [
        {
            "kind": "missing_fields",
            "labels": ["carrier name", "invoice number", "invoice date", "total", "Load ID", "BOL"],
        }
    ]
