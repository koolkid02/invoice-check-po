
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any


DATE_FIELDS = {
    "invoice_date",
    "service_date",
    "due_date",
}

MONEY_FIELDS = {
    "linehaul_usd",
    "fuel_usd",
    "detention_usd",
    "other_accessorials_usd",
    "tax_usd",
    "discount_usd",
    "lumper_usd",
    "toll_usd",
    "stop_off_usd",
    "total_usd",
}

PERCENTAGE_FIELDS = {
    "fuel_surcharge_percent",
}


def normalize_date(value: str) -> str:
    """Convert supported invoice dates to YYYY-MM-DD."""
    formats = [
        "%B %d, %Y",
        "%b %d, %Y",
        "%m/%d/%Y",
        "%Y-%m-%d",
    ]

    for date_format in formats:
        try:
            return datetime.strptime(value.strip(), date_format).date().isoformat()
        except ValueError:
            continue

    raise ValueError(f"Unsupported date format: {value}")


def normalize_money(value: str) -> Decimal:
    """Convert a USD amount into Decimal."""
    cleaned = (
        value.replace("$", "")
        .replace(",", "")
        .strip()
    )

    try:
        return Decimal(cleaned).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid money amount: {value}") from exc


def normalize_percentage(value: str) -> Decimal:
    """Convert a percentage into a numeric value, e.g. '32.0' -> Decimal('32.0')."""
    cleaned = value.replace("%", "").strip()

    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid percentage: {value}") from exc


def normalize_value(field: str, value: str) -> Any:
    if field in DATE_FIELDS:
        return normalize_date(value)

    if field in MONEY_FIELDS:
        return normalize_money(value)

    if field in PERCENTAGE_FIELDS:
        return normalize_percentage(value)

    return value.strip()


def normalize_observations(
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Convert extracted observations into canonical fields.

    Unmapped fields are ignored for now.
    Original evidence is retained for every mapped field.
    """

    fields = {}
    evidence = {}
    errors = []

    for observation in observations:
        field = observation.get("canonical_field")

        if not field:
            continue

        raw_value = observation["value"]

        try:
            normalized_value = normalize_value(field, raw_value)
        except ValueError as exc:
            errors.append({
                "field": field,
                "raw_value": raw_value,
                "error": str(exc),
                "page": observation.get("page"),
                "evidence": observation.get("evidence"),
            })
            continue

        fields[field] = normalized_value

        evidence.setdefault(field, []).append({
            "raw_value": raw_value,
            "page": observation.get("page"),
            "text": observation.get("evidence"),
        })

    return {
        "fields": fields,
        "evidence": evidence,
        "errors": errors,
    }
