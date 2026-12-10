"""Extract label-value observations from page text for US freight invoices.

This module preserves source labels, values, page numbers and evidence.
It does not make approval decisions or guess missing values.
"""

from __future__ import annotations

import re
from typing import Any

from .field_dictionary import FIELD_SPECS, canonical_field_for_label

FIXTURE_MARKER = "Expected workflow outcome (test fixture)"


def _known_aliases() -> tuple[str, ...]:
    aliases = {
        alias.strip()
        for spec in FIELD_SPECS
        for alias in (spec.name, *spec.aliases)
        if alias.strip()
    }
    return tuple(sorted(aliases, key=len, reverse=True))


_KNOWN_ALIASES = _known_aliases()


def _label_matches(line: str) -> list[re.Match[str]]:
    """Find known labels followed by a colon, including multiple labels per line."""
    alternatives = "|".join(re.escape(alias) for alias in _KNOWN_ALIASES)
    pattern = rf"(?<!\S)({alternatives})\s*:"
    return list(re.finditer(pattern, line, flags=re.IGNORECASE))


def _colon_observations(line: str) -> list[tuple[str, str]]:
    """Split lines such as 'EIN: ... MC: ... USDOT: ...' into observations."""
    matches = _label_matches(line)
    if not matches:
        return []

    observations: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        label = match.group(1).strip()
        value_start = match.end()
        value_end = matches[index + 1].start() if index + 1 < len(matches) else len(line)
        value = line[value_start:value_end].strip(" \t|;")
        if value:
            observations.append((label, value))
    return observations


def _fuel_surcharge_observations(line: str) -> list[tuple[str, str]] | None:
    """Split a combined fuel surcharge line into its rate and dollar amount."""
    match = re.match(
        r"^\s*Fuel\s+surcharge\s*\(\s*(\d+(?:\.\d+)?)\s*%\s*\)"
        r"\s*\$?\s*([\d,]+\.\d{2})\s*$",
        line,
        flags=re.IGNORECASE,
    )
    if not match:
        return None
    return [("Fuel surcharge percent", match.group(1), "fuel_surcharge_percent"), 
            ("Fuel surcharge", f"${match.group(2)}", "fuel_usd"),] 

def _same_line_observations(line: str) -> list[tuple[str, str]]:
    """Extract observations from one line, supporting colon and amount formats."""
    cleaned = line.strip()
    if not cleaned or cleaned.casefold() == "carrier details":
        return []

    fuel_observations = _fuel_surcharge_observations(cleaned)
    if fuel_observations is not None:
        return fuel_observations

    colon_pairs = _colon_observations(cleaned)
    if colon_pairs:
        return colon_pairs

    # Formats without a colon, e.g. "Linehaul $2,400.00".
    folded = cleaned.casefold()
    for alias in _KNOWN_ALIASES:
        if not folded.startswith(alias.casefold()):
            continue
        if len(cleaned) == len(alias) or not cleaned[len(alias)].isspace():
            continue
        value = cleaned[len(alias):].strip()
        if value:
            return [(cleaned[:len(alias)].strip(), value)]
    return []


def extract_key_value_pairs(pages: list[str]) -> list[dict[str, Any]]:
    """Extract same-line observations. Page numbers are 1-based."""
    observations: list[dict[str, Any]] = []

    for page_number, page_text in enumerate(pages, start=1):
        for line in page_text.splitlines():
            if FIXTURE_MARKER.casefold() in line.casefold():
                continue

            fuel_observations = _fuel_surcharge_observations(line)

            if fuel_observations is not None:
                for label, value, canonical_field in fuel_observations:
                    observations.append({
                        "label": label,
                        "value": value,
                        "canonical_field": canonical_field,
                        "page": page_number,
                        "evidence": line.strip(),
                    })
                continue

            for  label, value in _same_line_observations(line):
                observations.append({
                    "label": label,
                    "value": value,
                    "canonical_field": canonical_field_for_label(label),
                    "page": page_number,
                    "evidence": line.strip(),
                })

    return observations
