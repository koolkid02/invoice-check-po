"""AI reader tests. Offline and mocked: _http_post is replaced, so no test calls the network.

One opt-in live smoke test runs only when a key is set AND LIVE_LLM_TEST=1. It is skipped otherwise.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db as db_module
from app import llm_extract as llm
from app.config import llm_settings, load_thresholds
from app.extract import FIXTURE_MARKER, parse_fields, read_pdf, strip_fixture_lines

REPO_ROOT = Path(__file__).resolve().parents[1]
SENTINEL_KEY = "SENTINEL-KEY-VALUE-7731"
THRESHOLDS = load_thresholds()

DEMO_TEXT_FIELDS = {
    "01_accept_meridian.pdf": {
        "carrier_name": "Meridian Freight Carriers LLC",
        "ein": "84-7319264",
        "invoice_no": "MFC-2026-1184",
        "invoice_date": "December 2, 2026",
        "load_id": "LD-20481",
        "bol_number": "BOL-20481",
        "linehaul_usd": "$2,400.00",
        "fuel_usd": "$768.00",
        "detention_usd": "$0.00",
        "other_accessorials_usd": "$0.00",
        "total_usd": "$3,168.00",
    },
    "02_reject_northstar.pdf": {
        "carrier_name": "Northstar Logistics & Transport Inc.",
        "ein": "36-9182745",
        "invoice_no": "NLT-2026-0772",
        "invoice_date": "December 4, 2026",
        "load_id": "LD-30917",
        "bol_number": "BOL-30917",
        "linehaul_usd": "$4,440.00",
        "fuel_usd": "$1,420.80",
        "detention_usd": "$0.00",
        "other_accessorials_usd": "$0.00",
        "total_usd": "$5,860.80",
    },
    "03_review_blueridge.pdf": {
        "carrier_name": "Blue Ridge Transport Services LLC",
        "ein": "91-6248173",
        "invoice_no": "BRT-2026-0416",
        "invoice_date": "December 6, 2026",
        "load_id": None,
        "bol_number": None,
        "linehaul_usd": "$1,850.00",
        "fuel_usd": "$592.00",
        "detention_usd": "$0.00",
        "other_accessorials_usd": "$0.00",
        "total_usd": "$2,442.00",
    },
}


def _clean_text(name: str) -> str:
    text, error = read_pdf(REPO_ROOT / name, THRESHOLDS["max_pages"])
    assert error is None
    return strip_fixture_lines(text)


def _envelope(reply: dict | str) -> dict:
    text = reply if isinstance(reply, str) else json.dumps(reply)
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def _prompt_of(body: dict) -> str:
    return body["contents"][0]["parts"][0]["text"]


@pytest.fixture
def live_off(monkeypatch):
    """Turn the reader on for one test, with a sentinel key that must never leak."""
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", SENTINEL_KEY)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)


@pytest.fixture
def fake_http(monkeypatch):
    """Replace the network seam. Returns the list of calls; replies come from `responder`."""
    calls: list[dict] = []
    state = {"responder": None}

    def fake(url, headers, body, timeout):
        calls.append({"url": url, "headers": headers, "body": body, "timeout": timeout})
        return state["responder"](url, headers, body, timeout)

    monkeypatch.setattr(llm, "_http_post", fake)
    fake.calls = calls
    fake.state = state
    return fake


def _reply_for_demo(fields_by_number: dict):
    """Responder that picks the canned reply by an invoice number found in the prompt."""
    def respond(_url, _headers, body, _timeout):
        prompt = _prompt_of(body)
        for number, reply in fields_by_number.items():
            if number in prompt:
                return httpx.Response(200, json=_envelope(reply))
        return httpx.Response(200, json=_envelope({k: None for k in llm.FIELD_KEYS}))
    return respond


CANNED = {
    "MFC-2026-1184": DEMO_TEXT_FIELDS["01_accept_meridian.pdf"],
    "NLT-2026-0772": DEMO_TEXT_FIELDS["02_reject_northstar.pdf"],
    "BRT-2026-0416": DEMO_TEXT_FIELDS["03_review_blueridge.pdf"],
}


# ---------------------------------------------------------------- settings

def test_key_falls_back_from_gemini_to_llm_and_blank_counts_as_absent(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "   ")
    monkeypatch.setenv("LLM_API_KEY", "fallback-value")
    assert llm_settings()["api_key"] == "fallback-value"
    monkeypatch.setenv("GEMINI_API_KEY", "primary-value")
    assert llm_settings()["api_key"] == "primary-value"


def test_disabled_words_and_default_model(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    for word in ("1", "true", "yes", "YES"):
        monkeypatch.setenv("LLM_DISABLED", word)
        assert llm_settings()["disabled"] is True
    monkeypatch.setenv("LLM_DISABLED", "0")
    assert llm_settings()["disabled"] is False
    assert llm_settings()["model"] == "gemini-3.8-flash"


# ---------------------------------------------------------------- grounding

def _raw(**overrides) -> dict:
    raw = {key: None for key in llm.FIELD_KEYS}
    raw.update(overrides)
    return raw


def test_value_absent_from_text_is_dropped_and_named():
    text = "Load ID: LD-20481 BOL: BOL-20481"
    grounded, _evidence, dropped = llm.ground(_raw(load_id="LD-99999", bol_number="BOL-20481"), text)
    assert grounded["load_id"] is None
    assert grounded["bol_number"] == "BOL-20481"
    assert dropped == ["load_id"]


def test_dollar_amount_with_commas_grounds_to_two_decimals():
    text = "Linehaul $2,400.00\nInvoice total $3,168.00"
    grounded, evidence, dropped = llm.ground(_raw(linehaul_usd="$2,400", total_usd="3168"), text)
    assert grounded["linehaul_usd"] == "2400.00"
    assert grounded["total_usd"] == "3168.00"
    assert evidence["linehaul_usd"] == "Linehaul $2,400.00"
    assert dropped == []


def test_amount_does_not_match_inside_a_larger_number():
    text = "Invoice total $2,400.00"
    grounded, _e, dropped = llm.ground(_raw(total_usd="400.00"), text)
    assert grounded["total_usd"] is None
    assert dropped == ["total_usd"]


def test_malformed_identifiers_are_dropped():
    text = "EIN: 84-7319264 Load ID: LD-20481 BOL: BOL-20481"
    grounded, _e, dropped = llm.ground(
        _raw(ein="84-73192", load_id="LD 20481", bol_number="BOL20481"), text
    )
    assert grounded["ein"] is None and grounded["load_id"] is None and grounded["bol_number"] is None
    assert sorted(dropped) == ["bol_number", "ein", "load_id"]


def test_carrier_name_is_matched_case_insensitively():
    text = "meridian freight carriers llc\nFREIGHT INVOICE"
    grounded, _e, _d = llm.ground(_raw(carrier_name="Meridian Freight Carriers LLC"), text)
    assert grounded["carrier_name"] == "Meridian Freight Carriers LLC"


def test_invoice_date_is_parsed_to_iso_when_printed_verbatim():
    text = "Invoice Date: December 2, 2026"
    grounded, _e, _d = llm.ground(_raw(invoice_date="December 2, 2026"), text)
    assert grounded["invoice_date"] == "2026-12-02"
    grounded2, _e2, dropped2 = llm.ground(_raw(invoice_date="2026-12-02"), text)
    assert grounded2["invoice_date"] is None and dropped2 == ["invoice_date"]


def test_non_string_value_is_dropped():
    grounded, _e, dropped = llm.ground(_raw(total_usd=3168.0), "Invoice total $3,168.00")
    assert grounded["total_usd"] is None
    assert dropped == ["total_usd"]


# ---------------------------------------------------------------- resolve

def test_all_fields_agree_gives_pass_with_the_ai_values():
    text = _clean_text("01_accept_meridian.pdf")
    rule = parse_fields(text)
    grounded, evidence, dropped = llm.ground(CANNED["MFC-2026-1184"], text)
    resolved = llm.resolve(rule, grounded, evidence, dropped, "m")
    assert resolved["gate"]["result"] == "pass"
    assert resolved["gate"]["detail"] == "Read 11 fields with the AI reader. The standard reader agrees on 11."
    assert resolved["fields"]["total_usd"] == "3168.00"
    assert resolved["fields"]["service_date"] is None  # standard reader only, still present
    assert resolved["fields"]["linehaul_usd"] == rule["linehaul_usd"]
    assert resolved["fields"]["fuel_usd"] == rule["fuel_usd"]

def test_fuel_mis_mapped_to_linehaul_gives_review_naming_both_amounts():
    text = _clean_text("01_accept_meridian.pdf")
    rule = parse_fields(text)
    reply = dict(CANNED["MFC-2026-1184"], fuel_usd="$2,400.00")
    grounded, evidence, dropped = llm.ground(reply, text)
    resolved = llm.resolve(rule, grounded, evidence, dropped, "m")
    assert resolved["gate"]["result"] == "review"
    assert "$2,400.00" in resolved["gate"]["detail"] and "$768.00" in resolved["gate"]["detail"]
    assert resolved["gate"]["detail"].endswith("A person must confirm.")
    assert resolved["payload"]["disagreements"] == ["fuel_usd"]
    assert resolved["fields"]["fuel_usd"] == rule["fuel_usd"]

def test_ai_only_load_id_gives_review_and_is_not_approved():
    text = _clean_text("03_review_blueridge.pdf")
    rule = parse_fields(text)
    assert rule["load_id"] is None
    reply = dict(CANNED["BRT-2026-0416"], load_id="LD-41207")
    text_with_load = text + "\nLoad ID: LD-41207"
    grounded, evidence, dropped = llm.ground(reply, text_with_load)
    resolved = llm.resolve(rule, grounded, evidence, dropped, "m")
    assert resolved["gate"]["result"] == "review"
    assert resolved["payload"]["ai_only"] == ["load_id"]
    assert "found but not confirmed" in resolved["gate"]["detail"]
    assert resolved["fields"]["load_id"] is None

def test_standard_only_value_gives_review_while_ai_available():
    text = _clean_text("01_accept_meridian.pdf")
    rule = parse_fields(text)
    reply = dict(CANNED["MFC-2026-1184"], bol_number=None)
    grounded, evidence, dropped = llm.ground(reply, text)
    resolved = llm.resolve(rule, grounded, evidence, dropped, "m")
    assert resolved["gate"]["result"] == "review"
    assert resolved["payload"]["rule_only"] == ["bol_number"]
    assert resolved["fields"]["bol_number"] == "BOL-20481"


def test_unavailable_gives_skip_with_standard_values_and_no_review():
    rule = parse_fields(_clean_text("01_accept_meridian.pdf"))
    result = llm.unavailable(rule, "the AI reader is turned off")
    assert result["gate"]["result"] == "skip"
    assert result["gate"]["detail"] == (
        "Second reader not used: the AI reader is turned off. The standard reader was used alone."
    )
    assert result["payload"] == {"available": False, "reason": "the AI reader is turned off"}
    assert result["fields"]["total_usd"] == "3168.00"


# ---------------------------------------------------------------- unavailable paths

def test_disabled_reader_makes_no_call_and_no_cache_access(monkeypatch, fake_http, fresh_db):
    monkeypatch.setenv("LLM_DISABLED", "1")
    monkeypatch.setenv("GEMINI_API_KEY", SENTINEL_KEY)
    conn = db_module.connect()
    try:
        result = llm.read_and_resolve(conn, "abc", "text", {}, THRESHOLDS)
    finally:
        conn.close()
    assert fake_http.calls == []
    assert result["gate"]["result"] == "skip"
    assert "turned off" in result["gate"]["detail"]


def test_missing_key_reports_not_set_up(monkeypatch, fake_http):
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(llm.LlmUnavailable) as excinfo:
        llm.call_json("p", llm.SCHEMA, llm_settings(), 5)
    assert str(excinfo.value) == "the AI reader is not set up"
    assert fake_http.calls == []


def _raise_timeout(*_args):
    raise httpx.TimeoutException("slow")


def _raise_connection(*_args):
    raise ConnectionError("no route")


def _server_error(*_args):
    return httpx.Response(500, json={"error": "boom"})


def _empty_candidates(*_args):
    return httpx.Response(200, json={"candidates": []})


def _prose_reply(*_args):
    return httpx.Response(200, json=_envelope("not json at all"))


def _array_reply(*_args):
    return httpx.Response(200, json=_envelope("[1, 2, 3]"))


@pytest.mark.parametrize("responder,reason", [
    (_raise_timeout, "the AI service did not answer in time"),
    (_server_error, "the AI service returned an error"),
    (_empty_candidates, "the AI reply could not be read"),
    (_prose_reply, "the AI reply could not be read"),
    (_array_reply, "the AI reply could not be read"),
    (_raise_connection, "the AI service could not be reached"),
])
def test_failures_map_to_plain_reasons_without_the_key(live_off, fake_http, responder, reason):
    fake_http.state["responder"] = responder
    with pytest.raises(llm.LlmUnavailable) as excinfo:
        llm.call_json("prompt", llm.SCHEMA, llm_settings(), 5)
    assert excinfo.value.reason == reason
    assert SENTINEL_KEY not in str(excinfo.value)


def test_unavailable_reason_never_raises_out_of_read_and_resolve(live_off, fake_http, fresh_db):
    fake_http.state["responder"] = _raise_timeout
    rule = parse_fields(_clean_text("01_accept_meridian.pdf"))
    conn = db_module.connect()
    try:
        result = llm.read_and_resolve(conn, "sha-1", _clean_text("01_accept_meridian.pdf"), rule, THRESHOLDS)
    finally:
        conn.close()
    assert result["gate"]["result"] == "skip"
    assert "did not answer in time" in result["gate"]["detail"]
    assert SENTINEL_KEY not in json.dumps(result)


# ---------------------------------------------------------------- request shape

def test_key_travels_only_in_header_and_prompt_has_no_marker(live_off, fake_http, fresh_db):
    text = _clean_text("01_accept_meridian.pdf")
    assert FIXTURE_MARKER not in text
    fake_http.state["responder"] = _reply_for_demo(CANNED)
    conn = db_module.connect()
    try:
        llm.read_and_resolve(conn, "sha-req", text, parse_fields(text), THRESHOLDS)
    finally:
        conn.close()
    call = fake_http.calls[0]
    assert call["headers"]["x-goog-api-key"] == SENTINEL_KEY
    assert SENTINEL_KEY not in call["url"]
    assert SENTINEL_KEY not in json.dumps(call["body"])
    assert call["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    gen = call["body"]["generationConfig"]
    assert gen["responseMimeType"] == "application/json"
    assert gen["responseJsonSchema"] == llm.SCHEMA
    assert gen["temperature"] == 0
    assert call["timeout"] == THRESHOLDS["llm_timeout_seconds"]


def test_marker_in_text_is_refused_before_any_call(live_off, fake_http, fresh_db):
    conn = db_module.connect()
    try:
        with pytest.raises(ValueError):
            llm.read_and_resolve(conn, "sha-x", f"{FIXTURE_MARKER}\nline", {}, THRESHOLDS)
    finally:
        conn.close()
    assert fake_http.calls == []
    assert FIXTURE_MARKER not in llm.build_prompt("clean text")


# ---------------------------------------------------------------- cache

def test_second_read_of_same_bytes_makes_no_call(live_off, fake_http, fresh_db):
    text = _clean_text("01_accept_meridian.pdf")
    rule = parse_fields(text)
    fake_http.state["responder"] = _reply_for_demo(CANNED)
    conn = db_module.connect()
    try:
        first = llm.read_and_resolve(conn, "sha-cache", text, rule, THRESHOLDS)
        second = llm.read_and_resolve(conn, "sha-cache", text, rule, THRESHOLDS)
    finally:
        conn.close()
    assert len(fake_http.calls) == 1
    assert first == second


def test_different_model_misses_the_cache(live_off, fake_http, fresh_db, monkeypatch):
    text = _clean_text("01_accept_meridian.pdf")
    rule = parse_fields(text)
    fake_http.state["responder"] = _reply_for_demo(CANNED)
    conn = db_module.connect()
    try:
        llm.read_and_resolve(conn, "sha-model", text, rule, THRESHOLDS)
        monkeypatch.setenv("LLM_MODEL", "gemini-3.6-flash")
        llm.read_and_resolve(conn, "sha-model", text, rule, THRESHOLDS)
    finally:
        conn.close()
    assert len(fake_http.calls) == 2
    assert fake_http.calls[1]["url"].endswith("/models/gemini-3.6-flash:generateContent")


# ---------------------------------------------------------------- demo runs through HTTP

@pytest.fixture
def client(fresh_db):
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


def _tokens() -> dict:
    seed = json.loads((REPO_ROOT / "seed" / "seed.json").read_text(encoding="utf-8"))
    return {c["carrier_id"]: c["upload_token"] for c in seed["carriers"]}


def _run_demo(client, filename: str, carrier_id: str) -> tuple[str, dict]:
    data = (REPO_ROOT / filename).read_bytes()
    up = client.post(f"/api/upload/{_tokens()[carrier_id]}", files={"file": (filename, data, "application/pdf")})
    assert up.status_code == 200, up.text
    doc_id = up.json()["doc_id"]
    assert client.post(f"/api/run/{doc_id}").status_code == 202
    return doc_id, client.get(f"/api/invoices/{doc_id}").json()


def _ai_stage(detail: dict) -> dict:
    return next(s for s in detail["stages"] if s["stage"] == "AI")


@pytest.mark.parametrize("filename,carrier_id,expected", [
    ("01_accept_meridian.pdf", "CAR-MFC", "approve"),
    ("02_reject_northstar.pdf", "CAR-NLT", "reject"),
    ("03_review_blueridge.pdf", "CAR-BRT", "review"),
])
def test_demo_outcomes_with_canned_ai_reply(live_off, fake_http, client, filename, carrier_id, expected):
    fake_http.state["responder"] = _reply_for_demo(CANNED)
    _doc, detail = _run_demo(client, filename, carrier_id)
    assert detail["agent_outcome"] == expected
    ai = _ai_stage(detail)
    assert ai["label"] == "Reading invoice (AI)"
    assert ai["status"] == "done" and ai["result"] == "pass"
    payload = ai["payload"]
    assert payload["available"] is True
    assert payload["fields"]["total_usd"] is not None
    assert payload["evidence"]


def test_ai_disagreement_turns_demo_01_into_review(live_off, fake_http, client):
    reply = dict(CANNED["MFC-2026-1184"], fuel_usd="$2,400.00")
    fake_http.state["responder"] = _reply_for_demo({"MFC-2026-1184": reply})
    _doc, detail = _run_demo(client, "01_accept_meridian.pdf", "CAR-MFC")
    assert detail["agent_outcome"] == "review"
    assert _ai_stage(detail)["result"] == "review"
    assert "$2,400.00" in _ai_stage(detail)["detail"]


def test_second_upload_of_same_bytes_reuses_the_cached_reply(live_off, fake_http, client):
    fake_http.state["responder"] = _reply_for_demo(CANNED)
    first_id, first = _run_demo(client, "01_accept_meridian.pdf", "CAR-MFC")
    second_id, second = _run_demo(client, "01_accept_meridian.pdf", "CAR-MFC")
    assert len(fake_http.calls) == 1
    assert _ai_stage(first)["detail"] == _ai_stage(second)["detail"]
    assert _ai_stage(first)["payload"] == _ai_stage(second)["payload"]
    assert first["extracted"] == second["extracted"]
    assert second["agent_outcome"] == "reject"  # C4 duplicate, unchanged by the cache


def test_timeout_in_a_run_skips_the_ai_stage_and_hides_the_key(live_off, fake_http, client):
    fake_http.state["responder"] = _raise_timeout
    _doc, detail = _run_demo(client, "01_accept_meridian.pdf", "CAR-MFC")
    ai = _ai_stage(detail)
    assert ai["status"] == "skipped" and ai["result"] == "skip"
    assert "did not answer in time" in ai["detail"]
    assert detail["agent_outcome"] == "approve"
    assert SENTINEL_KEY not in json.dumps(detail)


# ---------------------------------------------------------------- live smoke test (opt-in)

def _live_enabled() -> bool:
    return bool(llm_settings()["api_key"]) and os.environ.get("LIVE_LLM_TEST") == "1"


@pytest.mark.skipif(not _live_enabled(), reason="live smoke test needs a key and LIVE_LLM_TEST=1")
def test_live_reader_reads_demo_01(monkeypatch, client):
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    _doc, detail = _run_demo(client, "01_accept_meridian.pdf", "CAR-MFC")
    assert _ai_stage(detail) is not None
    assert detail["extracted"]["total_usd"] == "3168.00"
    assert detail["extracted"]["linehaul_usd"] == "2400.00"
