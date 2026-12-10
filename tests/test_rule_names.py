"""Friendly rule names: pure tests, a reject through HTTP, and a carrier-view leak check.

No carrier-facing text may contain a check identifier. Keys named stage, seq, status, result and label
are internal and never displayed, so they are excluded from the leak check."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import checks as ch
from app.config import load_thresholds

REPO_ROOT = Path(__file__).resolve().parents[1]
SEED = json.loads((REPO_ROOT / "seed" / "seed.json").read_text(encoding="utf-8"))
TOKEN = {c["carrier_id"]: c["upload_token"] for c in SEED["carriers"]}
CHECK_ID = re.compile(r"\bC\d\b")
INTERNAL_KEYS = {"stage", "seq", "status", "result", "label"}
THRESHOLDS = load_thresholds()
D = Decimal


# ---------------------------------------------------------------- pure

def test_c1_review_rule_name():
    fields = {"carrier_name": None, "invoice_no": "X", "invoice_date": "2026-12-02",
              "total_usd": "1.00", "load_id": None, "bol_number": None}
    result = ch.c1_required_fields(fields)
    assert result["result"] == "review"
    assert result["rule"] == "Required details are missing from the invoice"


def test_c2_reject_rule_name():
    carriers = [{"carrier_id": "CAR-X", "name": "Other Co", "ein": "11-1111111", "status": "active"}]
    link = {"carrier_id": "CAR-MFC", "name": "Meridian"}
    result = ch.c2_carrier({"ein": "99-9999999", "carrier_name": "Nobody Co"}, link, carriers)
    assert result["result"] == "reject"
    assert result["rule"] == "Carrier is not on our approved list"


def test_c3_reject_rule_name():
    check, load = ch.c3_load_match({"load_id": "LD-1", "bol_number": None}, "CAR-MFC", [])
    assert check["result"] == "reject"
    assert check["rule"] == "Load does not belong to this carrier"
    assert load is None


def test_c3_review_rule_name():
    loads = [
        {"load_id": "LD-1", "carrier_id": "CAR-MFC", "bol_number": "BOL-1", "agreed_linehaul_usd": "1"},
        {"load_id": "LD-2", "carrier_id": "CAR-MFC", "bol_number": "BOL-2", "agreed_linehaul_usd": "1"},
    ]
    check, _load = ch.c3_load_match({"load_id": "LD-1", "bol_number": "BOL-2"}, "CAR-MFC", loads)
    assert check["result"] == "review"
    assert check["rule"] == "More than one load could match the invoice"


def test_c4_reject_rule_name():
    result = ch.c4_duplicate({"invoice_no": "NLT-1"}, "LD-1", [{"id": "earlier"}])
    assert result["rule"] == "Invoice was already billed against this load"


def test_c6_over_and_under_use_the_threshold_percent():
    over = ch.c6_linehaul(D("4440.00"), D("4000.00"), THRESHOLDS)
    under = ch.c6_linehaul(D("1000.00"), D("2400.00"), THRESHOLDS)
    assert over["result"] == "reject" and under["result"] == "reject"
    assert over["rule"] == "Linehaul is more than 10% over the agreed rate"
    assert under["rule"] == "Linehaul is more than 10% under the agreed rate"


def test_c6_review_and_missing_rule_names():
    review = ch.c6_linehaul(D("2450.00"), D("2400.00"), THRESHOLDS)
    assert review["result"] == "review"
    assert review["rule"] == "Linehaul differs from the agreed rate"
    missing = ch.c6_linehaul(None, D("2400.00"), THRESHOLDS)
    assert missing["rule"] == "Linehaul could not be checked"


@pytest.mark.parametrize("check_id", ["C7", "C8", "C9"])
def test_c7_to_c9_review_rule_names_are_plain(check_id):
    rule = {
        "C7": "Fuel surcharge does not match the fuel schedule",
        "C8": "Line items do not add up to the total",
        "C9": "Total is over the approval limit",
    }[check_id]
    assert ch.rule_name({"id": check_id, "result": "review", "detail": "x", "rule": rule}) == rule


def test_every_rule_name_is_free_of_check_identifiers():
    names = set(ch.FALLBACK_RULE_NAMES.values())
    names |= {
        "Required details are missing from the invoice", "Carrier is not on our approved list",
        "Carrier is not active with us", "Invoice is from a different carrier than this upload link",
        "Carrier could not be identified on the invoice", "Load does not belong to this carrier",
        "More than one load could match the invoice", "Invoice was already billed against this load",
        "Cumulative linehaul is more than the allowed amount", "Linehaul differs from the agreed rate",
        "Linehaul could not be checked", "Fuel surcharge does not match the fuel schedule",
        "Fuel surcharge could not be checked", "Line items do not add up to the total",
        "Line items could not be checked", "Total is over the approval limit", "Total could not be checked",
        "Check was not run",
    }
    for name in names:
        assert not CHECK_ID.search(name), name


def test_rule_name_falls_back_by_identifier_for_old_checks():
    assert ch.rule_name({"id": "C2", "result": "reject", "detail": "x"}) == "Carrier is not on our approved list"
    assert ch.rule_name({"id": "C9", "result": "review", "detail": "x"}) == "Total is over the approval limit"


# ---------------------------------------------------------------- HTTP

@pytest.fixture
def client(fresh_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _run_demo(client, carrier_id: str, filename: str) -> str:
    data = (REPO_ROOT / filename).read_bytes()
    up = client.post(f"/api/upload/{TOKEN[carrier_id]}", files={"file": (filename, data, "application/pdf")})
    assert up.status_code == 200, up.text
    doc_id = up.json()["doc_id"]
    assert client.post(f"/api/run/{doc_id}").status_code == 202
    return doc_id


def _strings(value, key=None):
    """Yield every string in a JSON value, skipping values under internal keys."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in INTERNAL_KEYS:
                continue
            yield from _strings(v, k)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, key)
    elif isinstance(value, str):
        yield value


def test_rejected_02_shows_the_friendly_rule_on_both_pages(client):
    doc_id = _run_demo(client, "CAR-NLT", "02_reject_northstar.pdf")

    pending_view = client.get(f"/api/upload/{TOKEN['CAR-NLT']}/status/{doc_id}").json()
    assert pending_view["failed_rules"] == []

    decision = client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "reject"})
    assert decision.status_code == 200, decision.text

    view = client.get(f"/api/upload/{TOKEN['CAR-NLT']}/status/{doc_id}").json()
    assert view["final_status"] == "rejected"
    assert view["failed_rules"] == ["Cumulative linehaul is more than the allowed amount"]

    reviewer = client.get(f"/api/invoices/{doc_id}").json()
    assert reviewer["failed_rules"] == ["Cumulative linehaul is more than the allowed amount"]


def test_carrier_view_has_no_check_identifier_in_any_displayed_text(client):
    doc_id = _run_demo(client, "CAR-NLT", "02_reject_northstar.pdf")
    client.post(f"/api/invoices/{doc_id}/decision", json={"decision": "reject"})
    view = client.get(f"/api/upload/{TOKEN['CAR-NLT']}/status/{doc_id}").json()
    for text in _strings(view):
        assert not CHECK_ID.search(text), text


def test_carrier_view_for_needs_info_has_no_check_identifier(client):
    doc_id = _run_demo(client, "CAR-BRT", "03_review_blueridge.pdf")
    client.post(f"/api/invoices/{doc_id}/info-request", json={"message": "Please send the Load ID and BOL."})
    view = client.get(f"/api/upload/{TOKEN['CAR-BRT']}/status/{doc_id}").json()
    for text in _strings(view):
        assert not CHECK_ID.search(text), text
