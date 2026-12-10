"""Canonical field dictionary for the US freight invoice workflow.

Defines canonical fields,common printed labels, value types and preferred extraction approach.
It does not parse PDFs or make approval decisions.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

ExtractionMode = Literal["deterministic", "semantic", "constant"]


@dataclass(frozen=True)
class FieldSpec:
    name: str
    category: str
    value_type: str
    description: str
    aliases: tuple[str, ...]
    extraction: ExtractionMode
    required: bool = False


FIELD_SPECS: tuple[FieldSpec, ...] = (
    # Invoice and shipment identifiers
    FieldSpec("invoice_no", "identifier", "string", "Carrier invoice number.", (
        "invoice number", "invoice no", "invoice #", "invoice", "inv no", "inv #",
    ), "deterministic", True),
    FieldSpec("load_id", "identifier", "string", "Internal or customer load/shipment identifier.", (
        "load id", "load number", "load no", "load #", "shipment id",
        "shipment number", "shipment reference", "load reference", "load ref",
    ), "deterministic", True),
    FieldSpec("bol_number", "identifier", "string", "Bill of Lading number.", (
        "bill of lading", "bill of lading number", "bol", "bol number", "bol #",
        "b/l number", "b/l #",
    ), "deterministic", True),
    FieldSpec("pro_number", "identifier", "string", "Carrier PRO or tracking number.", (
        "pro number", "pro no", "pro #", "progressive number", "tracking number",
    ), "deterministic"),
    FieldSpec("rate_confirmation_id", "identifier", "string", "Rate confirmation or load tender reference.", (
        "rate confirmation", "rate confirmation number", "rate con", "rate con #",
        "rc number", "load tender number", "tender number",
    ), "deterministic"),

    # Carrier identity
    FieldSpec("carrier_name", "carrier", "string", "Legal or trading name of the carrier issuing the invoice.", (
        "carrier", "carrier name", "vendor", "vendor name", "transportation provider",
        "service provider",
    ), "semantic", True),
    FieldSpec("ein", "carrier", "string", "US Employer Identification Number (EIN).", (
        "ein", "federal tax id", "federal ein", "tax id", "tin",
    ), "deterministic"),
    FieldSpec("mc_number", "carrier", "string", "Motor Carrier (MC) number.", (
        "mc", "mc number", "mc #", "motor carrier number", "docket number",
    ), "deterministic"),
    FieldSpec("usdot", "carrier", "string", "US Department of Transportation number.", (
        "usdot", "us dot", "dot number", "dot #", "usdot number",
    ), "deterministic"),

    # Dates and route
    FieldSpec("invoice_date", "date", "date", "Date the carrier issued the invoice.", (
        "invoice date", "date of invoice", "date issued", "issued date", "bill date",
    ), "deterministic", True),
    FieldSpec("service_date", "date", "date", "Date freight service was performed or delivered.", (
        "service date", "delivery date", "delivered date", "ship date", "shipment date",
        "pickup date", "date of service",
    ), "deterministic"),
    FieldSpec("due_date", "date", "date", "Invoice payment due date.", (
        "due date", "payment due", "payment due date", "pay by", "due",
    ), "deterministic"),
    FieldSpec("lane", "route", "string", "Freight lane, origin/destination or route description.", (
        "lane", "route", "origin destination", "origin/destination", "ship from/to",
        "pickup and delivery",
    ), "semantic"),

    # Freight charges — all canonical monetary values are USD
    FieldSpec("linehaul_usd", "amount", "money_usd", "Base transportation charge before fuel and accessorials.", (
        "linehaul", "line haul", "freight charge", "transportation charge",
        "base rate", "base freight", "linehaul charge",
    ), "deterministic"),
    FieldSpec("fuel_usd", "amount", "money_usd", "Fuel surcharge amount in USD.", ("fuel", "fuel surcharge amount", "fuel surcharge charge", "fsc amount", "fuel charge", "fuel adjustment"), "deterministic"),
    FieldSpec("detention_usd", "amount", "money_usd", "Detention charge in USD.", (
        "detention", "detention charge", "waiting time", "driver detention",
    ), "deterministic"),
    FieldSpec("other_accessorials_usd", "amount", "money_usd", "Other accessorial charges not represented by a dedicated field.", (
        "other accessorials", "other accessorial charges", "accessorials",
        "additional charges", "miscellaneous charges", "misc charges",
    ), "deterministic"),
    FieldSpec("tax_usd", "amount", "money_usd", "Tax amount, if separately charged.", (
        "tax", "sales tax", "tax amount", "taxes",
    ), "deterministic"),
    FieldSpec("discount_usd", "amount", "money_usd", "Discount or credit applied to the invoice.", (
        "discount", "deduction", "credit", "less discount",
    ), "deterministic"),
    FieldSpec("lumper_usd", "amount", "money_usd", "Lumper/unloading service charge in USD.", (
        "lumper", "lumper fee", "unloading", "unloading charge",
    ), "deterministic"),
    FieldSpec("toll_usd", "amount", "money_usd", "Toll charge in USD.", (
        "toll", "tolls", "toll charges",
    ), "deterministic"),
    FieldSpec("stop_off_usd", "amount", "money_usd", "Stop-off charge in USD.", (
        "stop off", "stop-off", "stop charge", "additional stop",
    ), "deterministic"),
    FieldSpec("total_usd", "amount", "money_usd", "Final invoice amount payable, represented in USD.", (
        "invoice total", "total", "total due", "amount due", "grand total",
        "total payable", "balance due",
    ), "deterministic", True),
    FieldSpec("currency_code", "amount", "currency_code", "Printed invoice currency; the US freight workflow expects USD.", (
        "currency", "currency code", "currency type",
    ), "deterministic"),

    # Quantities and rates
    FieldSpec("detention_hours", "quantity", "decimal", "Number of detention hours billed.", (
        "detention hours", "hours detained", "wait time hours", "waiting hours",
    ), "deterministic"),
    FieldSpec("weight_lbs", "quantity", "decimal", "Shipment weight in pounds.", (
        "weight", "shipment weight", "gross weight", "weight lbs", "lbs", "pounds",
    ), "deterministic"),
    FieldSpec("quantity", "quantity", "decimal", "Billed quantity where present (for example pallets or units).", (
        "quantity", "qty", "pallets", "units", "pieces",
    ), "deterministic"),
    FieldSpec("fuel_surcharge_percent", "rate", "percentage", "Printed fuel surcharge percentage.", (
        "fuel surcharge percent", "fuel surcharge %", "fsc percent", "fsc %",
        "fuel %", "fuel rate",
    ), "deterministic"),
)

FIELD_DICTIONARY: dict[str, FieldSpec] = {spec.name: spec for spec in FIELD_SPECS}


def _normalise_label(label: str) -> str:
    """Normalise a printed label for exact alias lookup."""
    label = label.casefold().strip()
    label = re.sub(r"[^a-z0-9]+", " ", label)
    return re.sub(r"\s+", " ", label).strip()


ALIAS_TO_FIELD: dict[str, str] = {
    _normalise_label(alias): spec.name
    for spec in FIELD_SPECS
    for alias in (spec.name, *spec.aliases)
}


def canonical_field_for_label(label: str) -> str | None:
    """Return a canonical field for a known label; None means semantic mapping is needed."""
    return ALIAS_TO_FIELD.get(_normalise_label(label))


def fields_by_category() -> dict[str, tuple[FieldSpec, ...]]:
    """Group field specs by category for display or downstream configuration."""
    grouped: dict[str, list[FieldSpec]] = {}
    for spec in FIELD_SPECS:
        grouped.setdefault(spec.category, []).append(spec)
    return {category: tuple(specs) for category, specs in grouped.items()}
