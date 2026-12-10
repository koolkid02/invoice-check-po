"""The eight checks (C1, C2, C3, C4, C6, C7, C8, C9) and the recommendation rule.

Pure functions: no database, no I/O. Money is Decimal. Each check returns
{"id", "result", "detail"} where result is pass, review, reject or skip.
skip means the check did not run; it never changes the recommendation (D-02: no C5).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

PASS = "pass"
REVIEW = "review"
REJECT = "reject"
SKIP = "skip"

CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def usd(value: Decimal) -> str:
    """Format a Decimal as dollars with cents and thousands separators, e.g. $6,140.00."""
    quantized = value.quantize(CENT, rounding=ROUND_HALF_UP)
    sign = "-" if quantized < 0 else ""
    return f"{sign}${abs(quantized):,.2f}"


def _check(check_id: str, result: str, detail: str, rule: str) -> dict:
    """rule is the friendly name shown to carriers and reviewers. It never contains an identifier."""
    return {"id": check_id, "result": result, "detail": detail, "rule": rule}


# Fallback names for checks stored before the rule key existed. Keyed by check identifier.
FALLBACK_RULE_NAMES = {
    "C1": "Required details are missing from the invoice",
    "C2": "Carrier is not on our approved list",
    "C3": "Load does not match this carrier",
    "C4": "Invoice was already billed against this load",
    "C6": "Cumulative linehaul exceeds the rate confirmation",
    "C7": "Fuel surcharge does not match the fuel schedule",
    "C8": "Line items do not add up to the total",
    "C9": "Total is over the approval limit",
}


def rule_name(check: dict) -> str:
    """Friendly name for a check. Uses the stored rule when present, else the fallback by identifier."""
    rule = check.get("rule")
    if rule:
        return rule
    return FALLBACK_RULE_NAMES.get(check.get("id"), "A check needs a closer look")


# ---------------------------------------------------------------- C1

REQUIRED_FIELDS = (
    ("carrier_name", "carrier name"),
    ("invoice_no", "invoice number"),
    ("invoice_date", "invoice date"),
    ("total_usd", "total"),
    ("load_id", "Load ID"),
    ("bol_number", "BOL"),
)
_LOAD_LABELS = {"Load ID", "BOL"}


def c1_required_fields(fields: dict) -> dict:
    missing = missing_labels(fields)
    if not missing:
        return _check("C1", PASS, "All required fields were found.", "Required details are on the invoice")
    if set(missing) <= _LOAD_LABELS:
        tail = "A person needs to confirm which load this is."
    else:
        tail = "A person needs to check the invoice."
    return _check(
        "C1", REVIEW, f"Missing: {', '.join(missing)}. {tail}",
        "Required details are missing from the invoice",
    )


def missing_labels(fields: dict) -> list[str]:
    """Labels of the required fields that are not on the invoice, in the order of REQUIRED_FIELDS."""
    return [label for key, label in REQUIRED_FIELDS if not fields.get(key)]


# ---------------------------------------------------------------- C2

def c2_carrier(fields: dict, link_carrier: dict, carriers: list[dict]) -> dict:
    """Match the carrier by EIN first, else by case-insensitive name."""
    ein = fields.get("ein")
    name = fields.get("carrier_name")
    if not ein and not name:
        return _check(
            "C2", REVIEW,
            "We could not find the carrier name or EIN on this invoice. "
            "A person needs to check who sent it.",
            "Carrier could not be identified on the invoice",
        )

    match = None
    if ein:
        match = next((c for c in carriers if c["ein"] and c["ein"] == ein), None)
    if match is None and name:
        wanted = name.strip().lower()
        match = next(
            (c for c in carriers if c["name"] and c["name"].strip().lower() == wanted),
            None,
        )
    if match is None:
        return _check("C2", REJECT, f"{name or ein} is not on the approved carrier list.",
                      "Carrier is not on our approved list")
    if match["status"] != "active":
        return _check("C2", REJECT, f"{match['name']} is not an active carrier.",
                      "Carrier is not active with us")
    if match["carrier_id"] != link_carrier["carrier_id"]:
        return _check(
            "C2", REJECT,
            f"This invoice is from {match['name']}, but this upload link belongs to "
            f"{link_carrier['name']}.",
            "Invoice is from a different carrier than this upload link",
        )
    return _check("C2", PASS, f"{match['name']} is on the approved carrier list and active.",
                  "Carrier is on the approved list")


# ---------------------------------------------------------------- C3

def candidate_load_ids(fields: dict, link_carrier_id: str, loads: list[dict]) -> list[str]:
    """Load IDs of this carrier's loads that match the invoice Load ID or BOL. C3 uses the same predicate."""
    return [load["load_id"] for load in _candidates(fields, link_carrier_id, loads)]


def _candidates(fields: dict, link_carrier_id: str, loads: list[dict]) -> list[dict]:
    load_id = fields.get("load_id")
    bol = fields.get("bol_number")
    return [
        load for load in loads
        if load["carrier_id"] == link_carrier_id
        and ((load_id and load["load_id"] == load_id) or (bol and load["bol_number"] == bol))
    ]


def c3_load_match(fields: dict, link_carrier_id: str, loads: list[dict]) -> tuple[dict, dict | None]:
    """Return (check, matched_load_or_None). Candidates: this carrier's loads matching Load ID or BOL."""
    load_id = fields.get("load_id")
    bol = fields.get("bol_number")
    candidates = _candidates(fields, link_carrier_id, loads)
    if not candidates:
        detail = (
            f"No load {load_id or '(none)'} with BOL {bol or '(none)'} belongs to this carrier."
        )
        return _check("C3", REJECT, detail, "Load does not belong to this carrier"), None
    if len(candidates) == 1:
        load = candidates[0]
        return _check("C3", PASS, f"Matched load {load['load_id']} for this carrier.",
                      "Load matches this carrier"), load
    ids = ", ".join(load["load_id"] for load in candidates)
    return (
        _check(
            "C3", REVIEW,
            f"More than one load could match this invoice ({ids}). "
            "A person needs to confirm which one.",
            "More than one load could match the invoice",
        ),
        None,
    )


# ---------------------------------------------------------------- C4

def c4_duplicate(fields: dict, load_id: str | None, prior_rows: list) -> dict:
    """prior_rows are other invoices with the same invoice number and load (caller excludes this one)."""
    invoice_no = fields.get("invoice_no")
    if not load_id:
        return _check("C4", SKIP, "Not run: no single load was matched.", "Check was not run")
    if prior_rows:
        return _check(
            "C4", REJECT,
            f"Invoice {invoice_no} was already billed against load {load_id}. This is a duplicate.",
            "Invoice was already billed against this load",
        )
    return _check(
        "C4", PASS,
        f"Invoice {invoice_no} has not been billed against load {load_id} before.",
        "Invoice is not a duplicate",
    )


# ---------------------------------------------------------------- C6

def c6_linehaul(
    linehaul: Decimal | None,
    agreed: Decimal | None,
    thresholds: dict,
    *,
    prior_linehaul: Decimal | None = None,
    unresolved_prior: bool = False,
) -> dict:
    # In cumulative mode, the rate confirmation is a load-level commitment.
    if prior_linehaul is not None:
        if linehaul is None:
            return _check("C6", REVIEW, "Linehaul is missing from the invoice. A person needs to check it.", "Linehaul could not be checked")
        if agreed is None or agreed <= 0:
            return _check("C6", REVIEW, "The rate confirmation has no valid agreed linehaul. A person needs to check it.", "Linehaul could not be checked")
        cumulative = prior_linehaul + linehaul
        if unresolved_prior:
            return _check("C6", REVIEW,
                f"This invoice brings provisional cumulative linehaul to {usd(cumulative)} against the agreed {usd(agreed)}. A previous invoice for this load is still awaiting a final decision.",
                "Earlier invoice for this load is not finalized")
        allowance = max(thresholds["linehaul_tolerance_usd"], agreed * thresholds["linehaul_pass_pct"] / HUNDRED)
        reject_limit = agreed * thresholds["linehaul_reject_pct"] / HUNDRED
        excess = cumulative - agreed
        if excess <= allowance:
            remaining = max(agreed - cumulative, Decimal("0"))
            suffix = f" {usd(remaining)} remains available for a later invoice." if remaining else " The commitment is fully billed."
            return _check("C6", PASS,
                f"Cumulative linehaul billed is {usd(cumulative)} against the agreed {usd(agreed)}.{suffix}",
                "Cumulative linehaul is within the rate confirmation")
        if excess <= reject_limit:
            return _check("C6", REVIEW,
                f"Cumulative linehaul {usd(cumulative)} exceeds the agreed {usd(agreed)} by {usd(excess)}. A person needs to check it.",
                "Cumulative linehaul exceeds the rate confirmation")
        pct = (excess / agreed * HUNDRED).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return _check("C6", REJECT,
            f"Cumulative linehaul {usd(cumulative)} exceeds the agreed {usd(agreed)} by {pct}%, over the {thresholds['linehaul_reject_pct']}% limit.",
            "Cumulative linehaul is more than the allowed amount")

    if linehaul is None:
        return _check("C6", REVIEW, "Linehaul is missing from the invoice. A person needs to check it.",
                      "Linehaul could not be checked")
    if agreed is None:
        return _check("C6", REVIEW, "The rate confirmation has no agreed linehaul. A person needs to check it.",
                      "Linehaul could not be checked")
    if agreed <= 0:
        return _check("C6", REVIEW, "The agreed linehaul on the load is zero. A person needs to check it.",
                      "Linehaul could not be checked")

    diff = abs(linehaul - agreed)
    pass_pct = thresholds["linehaul_pass_pct"]
    reject_pct = thresholds["linehaul_reject_pct"]
    pass_limit = max(thresholds["linehaul_tolerance_usd"], agreed * pass_pct / HUNDRED)
    reject_limit = agreed * reject_pct / HUNDRED
    direction = "over" if linehaul > agreed else "under"
    pct_of_agreed = (diff / agreed * HUNDRED).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    if diff <= pass_limit:
        return _check(
            "C6", PASS,
            f"Linehaul {usd(linehaul)} is within the allowed range of the agreed {usd(agreed)}.",
            "Linehaul matches the agreed rate",
        )
    if diff <= reject_limit:
        return _check(
            "C6", REVIEW,
            f"Linehaul {usd(linehaul)} is {usd(diff)} {direction} the agreed {usd(agreed)}. "
            "A person needs to check it.",
            "Linehaul differs from the agreed rate",
        )
    return _check(
        "C6", REJECT,
        f"Linehaul {usd(linehaul)} is {pct_of_agreed}% {direction} the agreed {usd(agreed)}. "
        f"That is over the {reject_pct}% limit.",
        f"Linehaul is more than {reject_pct}% {direction} the agreed rate",
    )


# ---------------------------------------------------------------- C7

def c7_fsc(
    agreed_linehaul: Decimal | None,
    fuel: Decimal | None,
    rate_percent: Decimal | None,
    fuel_surcharge_applicable: bool,
    fsc_basis: str | None,
    thresholds: dict,
) -> dict:

    # Case 1: FSC does not apply to this load.
    if not fuel_surcharge_applicable:
        if fuel is None:
            fuel = Decimal("0")

        if fuel < 0:
            return _check(
                "C7", REVIEW,
                "The invoiced fuel surcharge is negative. A person needs to check it.",
                "Fuel surcharge could not be checked",
            )

        if fuel > thresholds["fsc_tolerance_usd"]:
            return _check(
                "C7", REJECT,
                f"Fuel surcharge of {usd(fuel)} was charged, "
                "but this load is not eligible for FSC.",
                "Fuel surcharge was charged when not applicable",
            )

        return _check(
            "C7", PASS,
            "No fuel surcharge was charged, as expected.",
            "Fuel surcharge is not applicable",
        )

    # Case 2: FSC applies, so validate the reference data.
    if agreed_linehaul is None or fuel is None:
        return _check(
            "C7", REVIEW,
            "Agreed linehaul or invoiced fuel is missing.",
            "Fuel surcharge could not be checked",
        )

    if agreed_linehaul <= 0:
        return _check(
            "C7", REVIEW,
            "Agreed linehaul must be greater than zero.",
            "Fuel surcharge could not be checked",
        )

    if rate_percent is None:
        return _check(
            "C7", REVIEW,
            "No applicable fuel schedule rate was found.",
            "Fuel surcharge could not be checked",
        )

    if rate_percent < 0:
        return _check(
            "C7", REVIEW,
            "The fuel schedule contains a negative rate.",
            "Fuel surcharge could not be checked",
        )

    if fuel < 0:
        return _check(
            "C7", REVIEW,
            "The invoiced fuel surcharge is negative.",
            "Fuel surcharge could not be checked",
        )

    # Only support the calculation basis we have implemented.
    if fsc_basis != "agreed_linehaul":
        return _check(
            "C7", REVIEW,
            f"Unsupported FSC calculation basis: {fsc_basis}.",
            "Fuel surcharge could not be checked",
        )

    expected = agreed_linehaul * rate_percent / HUNDRED
    diff = abs(fuel - expected)

    if diff <= thresholds["fsc_tolerance_usd"]:
        return _check(
            "C7", PASS,
            f"Fuel {usd(fuel)} matches {rate_percent}% "
            f"of agreed linehaul ({usd(expected)}).",
            "Fuel surcharge matches the fuel schedule",
        )

    return _check(
        "C7", REVIEW,
        f"Fuel {usd(fuel)} does not match "
        f"{rate_percent}% of agreed linehaul ({usd(expected)}).",
        "Fuel surcharge does not match the fuel schedule",
    )

# ---------------------------------------------------------------- C8


def c8_totals(
    linehaul: Decimal | None,
    fuel: Decimal | None,
    total: Decimal | None,
    thresholds: dict,
    detention: Decimal | None = None,
    other: Decimal | None = None,
    tax: Decimal | None = None,
    discount: Decimal | None = None,
    lumper: Decimal | None = None,
    toll: Decimal | None = None,
    stop_off: Decimal | None = None,
) -> dict:

    # Required values
    if linehaul is None or fuel is None or total is None:
        return _check(
            "C8", REVIEW,
            "A required invoice amount is missing.",
            "Line items could not be checked",
        )

    # Optional components: None means no separately reported charge.
    # Only use this default if extraction has confirmed the field is absent.
    detention = detention if detention is not None else Decimal("0")
    other = other if other is not None else Decimal("0")
    tax = tax if tax is not None else Decimal("0")
    discount = discount if discount is not None else Decimal("0")
    lumper = lumper if lumper is not None else Decimal("0")
    toll = toll if toll is not None else Decimal("0")
    stop_off = stop_off if stop_off is not None else Decimal("0")

    computed = (
        linehaul
        + fuel
        + detention
        + other
        + tax
        + lumper
        + toll
        + stop_off
        - discount
    )

    if abs(computed - total) <= thresholds["total_tolerance_usd"]:
        return _check(
            "C8", PASS,
            f"Invoice components add up to {usd(computed)}, "
            f"matching the invoice total of {usd(total)}.",
            "Line items add up to the total",
        )

    return _check(
        "C8", REVIEW,
        f"Invoice components add up to {usd(computed)}, "
        f"but the invoice total is {usd(total)}.",
        "Line items do not add up to the total",
    )
# ---------------------------------------------------------------- C9

def c9_limit(total: Decimal | None, thresholds: dict) -> dict:
    limit = thresholds["approval_limit_usd"]
    if total is None:
        return _check("C9", REVIEW, "The invoice total is missing. A person needs to check it.",
                      "Total could not be checked")
    if total > limit:
        return _check(
            "C9", REVIEW,
            f"Total {usd(total)} is over the {usd(limit)} limit. A person must approve it.",
            "Total is over the approval limit",
        )
    return _check("C9", PASS, f"Total {usd(total)} is within the {usd(limit)} limit.",
                  "Total is within the approval limit")


# ---------------------------------------------------------------- recommendation

def recommend(checks: list[dict]) -> tuple[str, list[dict]]:
    """Worst result wins: any reject gives reject, else any review gives review, else approve.

    Returns (outcome, reasons). reasons lists id, result and detail for review and reject checks.
    Skip results never change the outcome and are not listed as reasons.
    """
    results = {c["result"] for c in checks}
    if not checks:
        return "review", []

    if REJECT in results:
        outcome = "reject"
    elif REVIEW in results:
        outcome = "review"
    else:
        outcome = "approve"
    reasons = [
        {"id": c["id"], "result": c["result"], "detail": c["detail"]}
        for c in checks
        if c["result"] in (REVIEW, REJECT)
    ]
    return outcome, reasons
