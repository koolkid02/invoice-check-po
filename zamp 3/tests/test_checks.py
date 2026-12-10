"""Pure unit tests for the eight checks and recommend(). No database."""

from __future__ import annotations

from decimal import Decimal

from app import checks as ch

D = Decimal

CARRIERS = [
    {"carrier_id": "CAR-MFC", "name": "Meridian Freight Carriers LLC", "ein": "84-7319264", "status": "active"},
    {"carrier_id": "CAR-NLT", "name": "Northstar Logistics & Transport Inc.", "ein": "36-9182745", "status": "active"},
    {"carrier_id": "CAR-BRT", "name": "Blue Ridge Transport Services LLC", "ein": "91-6248173", "status": "active"},
    {"carrier_id": "CAR-OLD", "name": "Retired Haulers Co", "ein": "11-1111111", "status": "inactive"},
]
LINK_MFC = CARRIERS[0]

LOADS = [
    {"load_id": "LD-20481", "carrier_id": "CAR-MFC", "bol_number": "BOL-20481", "agreed_linehaul_usd": "2400.00"},
    {"load_id": "LD-50118", "carrier_id": "CAR-MFC", "bol_number": "BOL-50118", "agreed_linehaul_usd": "4500.00"},
    {"load_id": "LD-41207", "carrier_id": "CAR-BRT", "bol_number": "BOL-41207", "agreed_linehaul_usd": "1850.00"},
    {"load_id": "LD-41388", "carrier_id": "CAR-BRT", "bol_number": "BOL-41388", "agreed_linehaul_usd": "1900.00"},
]


def full_fields(**overrides) -> dict:
    fields = {
        "carrier_name": "Meridian Freight Carriers LLC",
        "ein": "84-7319264",
        "invoice_no": "MFC-2026-1184",
        "invoice_date": "2026-12-02",
        "load_id": "LD-20481",
        "bol_number": "BOL-20481",
        "linehaul_usd": "2400.00",
        "fuel_usd": "768.00",
        "detention_usd": "0.00",
        "other_accessorials_usd": "0.00",
        "total_usd": "3168.00",
    }
    fields.update(overrides)
    return fields


# ---------------------------------------------------------------- C1

def test_c1_all_required_fields_pass():
    result = ch.c1_required_fields(full_fields())
    assert result["id"] == "C1"
    assert result["result"] == "pass"


def test_c1_missing_load_and_bol_gives_review_with_plain_detail():
    result = ch.c1_required_fields(full_fields(load_id=None, bol_number=None))
    assert result["result"] == "review"
    assert result["detail"] == "Missing: Load ID, BOL. A person needs to confirm which load this is."


def test_c1_missing_other_field_gives_review_listing_it():
    result = ch.c1_required_fields(full_fields(invoice_date=None))
    assert result["result"] == "review"
    assert "invoice date" in result["detail"]


# ---------------------------------------------------------------- C2

def test_c2_ein_match_on_link_carrier_passes():
    result = ch.c2_carrier(full_fields(), LINK_MFC, CARRIERS)
    assert result["result"] == "pass"


def test_c2_no_ein_and_no_name_gives_review():
    result = ch.c2_carrier(full_fields(ein=None, carrier_name=None), LINK_MFC, CARRIERS)
    assert result["result"] == "review"


def test_c2_unknown_carrier_gives_reject():
    result = ch.c2_carrier(full_fields(ein="99-9999999", carrier_name="Nobody Logistics"), LINK_MFC, CARRIERS)
    assert result["result"] == "reject"


def test_c2_inactive_carrier_gives_reject():
    result = ch.c2_carrier(full_fields(ein="11-1111111", carrier_name="Retired Haulers Co"),
                           CARRIERS[3], CARRIERS)
    assert result["result"] == "reject"
    assert "not an active carrier" in result["detail"]


def test_c2_other_carrier_than_link_gives_reject():
    # Invoice is from Northstar but the link belongs to Meridian.
    fields = full_fields(ein="36-9182745", carrier_name="Northstar Logistics & Transport Inc.")
    result = ch.c2_carrier(fields, LINK_MFC, CARRIERS)
    assert result["result"] == "reject"


def test_c2_name_match_is_case_insensitive_when_ein_missing():
    fields = full_fields(ein=None, carrier_name="meridian freight carriers llc")
    result = ch.c2_carrier(fields, LINK_MFC, CARRIERS)
    assert result["result"] == "pass"


# ---------------------------------------------------------------- C3

def test_c3_exactly_one_load_passes_and_returns_it():
    check, load = ch.c3_load_match(full_fields(), "CAR-MFC", LOADS)
    assert check["result"] == "pass"
    assert load["load_id"] == "LD-20481"


def test_c3_no_matching_load_gives_reject():
    fields = full_fields(load_id="LD-99999", bol_number="BOL-99999")
    check, load = ch.c3_load_match(fields, "CAR-MFC", LOADS)
    assert check["result"] == "reject"
    assert check["detail"] == "No load LD-99999 with BOL BOL-99999 belongs to this carrier."
    assert load is None


def test_c3_load_of_another_carrier_gives_reject():
    fields = full_fields(load_id="LD-41207", bol_number="BOL-41207")
    check, load = ch.c3_load_match(fields, "CAR-MFC", LOADS)
    assert check["result"] == "reject"
    assert load is None


def test_c3_two_candidates_gives_review():
    # Load ID points at one Blue Ridge load, BOL at the other.
    fields = full_fields(load_id="LD-41207", bol_number="BOL-41388")
    check, load = ch.c3_load_match(fields, "CAR-BRT", LOADS)
    assert check["result"] == "review"
    assert load is None


# ---------------------------------------------------------------- C4

def test_c4_prior_invoice_same_no_and_load_gives_reject():
    result = ch.c4_duplicate(full_fields(), "LD-20481", [{"id": "earlier"}])
    assert result["result"] == "reject"
    assert "already billed" in result["detail"]


def test_c4_no_prior_invoice_passes():
    result = ch.c4_duplicate(full_fields(), "LD-20481", [])
    assert result["result"] == "pass"


def test_c4_skipped_when_no_single_load():
    result = ch.c4_duplicate(full_fields(), None, [])
    assert result["result"] == "skip"


# ---------------------------------------------------------------- C6

def test_c6_exactly_25_dollars_under_passes(thresholds):
    assert ch.c6_linehaul(D("975.00"), D("1000.00"), thresholds)["result"] == "pass"


def test_c6_exactly_25_dollars_over_passes(thresholds):
    assert ch.c6_linehaul(D("1025.00"), D("1000.00"), thresholds)["result"] == "pass"


def test_c6_just_over_25_dollars_gives_review(thresholds):
    assert ch.c6_linehaul(D("1025.01"), D("1000.00"), thresholds)["result"] == "review"


def test_c6_exactly_2_percent_passes(thresholds):
    # Agreed 2400: 2 percent is 48.00, which is larger than the $25 floor.
    assert ch.c6_linehaul(D("2448.00"), D("2400.00"), thresholds)["result"] == "pass"


def test_c6_just_over_2_percent_gives_review(thresholds):
    assert ch.c6_linehaul(D("2448.01"), D("2400.00"), thresholds)["result"] == "review"


def test_c6_exactly_10_percent_gives_review(thresholds):
    # Agreed 1000: 10 percent is 100.00.
    assert ch.c6_linehaul(D("1100.00"), D("1000.00"), thresholds)["result"] == "review"


def test_c6_just_over_10_percent_gives_reject(thresholds):
    assert ch.c6_linehaul(D("1100.01"), D("1000.00"), thresholds)["result"] == "reject"


def test_c6_demo_02_is_reject(thresholds):
    # 4440 against 4000 agreed is 11 percent over.
    result = ch.c6_linehaul(D("4440.00"), D("4000.00"), thresholds)
    assert result["result"] == "reject"
    assert "11.0%" in result["detail"]


def test_c6_missing_linehaul_gives_review(thresholds):
    assert ch.c6_linehaul(None, D("1000.00"), thresholds)["result"] == "review"


# ---------------------------------------------------------------- C7

def test_c7_matches_schedule_passes(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("768.00"), D("32.0"), True, "agreed_linehaul", thresholds)["result"] == "pass"


def test_c7_exactly_plus_one_dollar_passes(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("769.00"), D("32.0"), True, "agreed_linehaul", thresholds)["result"] == "pass"


def test_c7_exactly_minus_one_dollar_passes(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("767.00"), D("32.0"), True, "agreed_linehaul", thresholds)["result"] == "pass"


def test_c7_just_over_one_dollar_gives_review(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("769.01"), D("32.0"), True, "agreed_linehaul", thresholds)["result"] == "review"


def test_c7_just_under_one_dollar_gives_review(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("766.99"), D("32.0"), True, "agreed_linehaul", thresholds)["result"] == "review"


def test_c7_no_schedule_row_gives_review(thresholds):
    assert ch.c7_fsc(D("2400.00"), D("768.00"), None, True, "agreed_linehaul", thresholds)["result"] == "review"


# ---------------------------------------------------------------- C8

def test_c8_items_add_up_passes(thresholds):
    result = ch.c8_totals(D("2400.00"), D("768.00"), D("3168.00"), thresholds)
    assert result["result"] == "pass"


def test_c8_exactly_one_dollar_apart_passes(thresholds):
    assert ch.c8_totals(D("2400"), D("768"), D("3169.00"), thresholds)["result"] == "pass"


def test_c8_one_dollar_and_one_cent_apart_gives_review(thresholds):
    assert ch.c8_totals(D("2400"), D("768"), D("3169.01"), thresholds)["result"] == "review"


def test_c8_missing_number_gives_review(thresholds):
    assert ch.c8_totals(D("2400"), None, D("3168"), thresholds)["result"] == "review"


# ---------------------------------------------------------------- C9

def test_c9_exactly_limit_passes(thresholds):
    assert ch.c9_limit(D("6000.00"), thresholds)["result"] == "pass"


def test_c9_one_cent_over_limit_gives_review(thresholds):
    assert ch.c9_limit(D("6000.01"), thresholds)["result"] == "review"


def test_c9_over_limit_detail_is_plain(thresholds):
    result = ch.c9_limit(D("6140.00"), thresholds)
    assert result["detail"] == "Total $6,140.00 is over the $6,000.00 limit. A person must approve it."


# ---------------------------------------------------------------- recommend()

def _chk(result: str, check_id: str = "CX") -> dict:
    return {"id": check_id, "result": result, "detail": f"{check_id} {result}"}


def test_recommend_all_pass_is_approve():
    outcome, reasons = ch.recommend([_chk("pass", "C1"), _chk("pass", "C2")])
    assert outcome == "approve"
    assert reasons == []


def test_recommend_any_reject_is_reject_even_with_review():
    outcome, reasons = ch.recommend([_chk("review", "C1"), _chk("reject", "C2")])
    assert outcome == "reject"
    assert [r["id"] for r in reasons] == ["C1", "C2"]


def test_recommend_review_only_is_review():
    outcome, _ = ch.recommend([_chk("pass", "C1"), _chk("review", "C9")])
    assert outcome == "review"


def test_recommend_ignores_skip():
    outcome, reasons = ch.recommend([_chk("pass", "C1"), _chk("skip", "C3"), _chk("skip", "C4")])
    assert outcome == "approve"
    assert reasons == []


def test_recommend_skip_does_not_hide_a_review():
    outcome, reasons = ch.recommend([_chk("review", "C1"), _chk("skip", "C3")])
    assert outcome == "review"
    assert [r["id"] for r in reasons] == ["C1"]


def test_usd_formatting():
    assert ch.usd(D("6140")) == "$6,140.00"
    assert ch.usd(D("0.5")) == "$0.50"


def test_c6_split_invoice_within_commitment_passes(thresholds):
    result = ch.c6_linehaul(
        D("900.00"), D("2400.00"), thresholds,
        prior_linehaul=D("1500.00"),
    )
    assert result["result"] == "pass"
    assert "$2,400.00" in result["detail"]


def test_c6_cumulative_overage_is_review_or_reject(thresholds):
    review = ch.c6_linehaul(
        D("1100.00"), D("2400.00"), thresholds,
        prior_linehaul=D("1500.00"),
    )
    reject = ch.c6_linehaul(
        D("1200.00"), D("2400.00"), thresholds,
        prior_linehaul=D("1500.00"),
    )
    assert review["result"] == "review"  # 8.3% over
    assert reject["result"] == "reject"  # 12.5% over


def test_c6_unresolved_prior_invoice_forces_review(thresholds):
    result = ch.c6_linehaul(
        D("900.00"), D("2400.00"), thresholds,
        prior_linehaul=D("1500.00"), unresolved_prior=True,
    )
    assert result["result"] == "review"
    assert "awaiting a final decision" in result["detail"]
