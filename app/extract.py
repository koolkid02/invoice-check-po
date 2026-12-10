"""PDF text reading and field parsing. Input is untrusted; every failure becomes an error code."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pdfplumber
import pytesseract
from pdf2image import convert_from_path
FIXTURE_MARKER = "Expected workflow outcome (test fixture)"
CENT = Decimal("0.01")


def parse_money(text: str) -> Decimal:
    cleaned = text.replace("$", "").replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError("not a money amount") from exc


def money_str(value: Decimal) -> str:
    """Normalize to a plain string with exactly two decimals, e.g. '2400.00'."""
    return f"{value.quantize(CENT):.2f}"



def read_pdf(path: Path | str, max_pages: int) -> tuple[str, str | None]:
    """Read embedded PDF text, using OCR for pages without a text layer."""
    try:
        with pdfplumber.open(str(path)) as pdf:
            if len(pdf.pages) > max_pages:
                return "", "too_many_pages"

            page_texts = []

            for index, page in enumerate(pdf.pages):
                text = page.extract_text() or ""

                if not text.strip():
                    images = convert_from_path(
                        str(path),
                        first_page=index + 1,
                        last_page=index + 1,
                        dpi=200,
                        timeout=30,
                    )

                    if images:
                        text = pytesseract.image_to_string(
                            images[0],
                            config="--psm 6",
                        )

                page_texts.append(text)

    except Exception as exc:
        print(f"PDF reading failed: {type(exc).__name__}: {exc}")
        return "", "unreadable"

    text = "\n".join(page_texts)

    if not text.strip():
        return "", "no_text"

    return text, None

def read_pdf_pages(path: Path | str, max_pages: int) -> tuple[list[str], str | None]:
    try:
        with pdfplumber.open(str(path)) as pdf:
            if len(pdf.pages) > max_pages:
                return [], "too_many_pages"

            pages = [page.extract_text() or "" for page in pdf.pages]

    except Exception as exc:
        print(f"PDF reading failed: {type(exc).__name__}: {exc}")
        return [], "unreadable"

    if not any(page.strip() for page in pages):
        return [], "no_text"

    return pages, None

def strip_fixture_lines(text: str) -> str:
    """Drop each line containing the fixture marker and the single line directly after it."""
    kept: list[str] = []
    skip_next = False
    for line in text.split("\n"):
        if FIXTURE_MARKER in line:
            skip_next = True
            continue
        if skip_next:
            skip_next = False
            continue
        kept.append(line)
    return "\n".join(kept)


def _search(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text)
    return match.group(1).strip() if match else None


def _money_line(label: str, text: str) -> str | None:
    pattern = (
        rf"^{re.escape(label)}\s*:?\s*"
        rf"\$?([\d,]+\.\d{{2}})\s*$")
    match = re.search(pattern, text, flags=re.MULTILINE | re.IGNORECASE)
    return money_str(parse_money(match.group(1))) if match else None


def _carrier_name(text: str) -> str | None:
    explicit_name = _search(r"Carrier Name:\s*([^\n]+)", text)
    if explicit_name:
        return explicit_name

    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.strip().lower() == "freight invoice":
            if index == 0:
                return None
            return lines[index - 1].strip() or None

    return None


def _invoice_date(text: str) -> str | None:
    raw = _search(r"Invoice Date:\s*([A-Za-z]+ \d{1,2}, \d{4})", text)
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%B %d, %Y").date().isoformat()
    except ValueError:
        return None


def parse_fields(text: str) -> dict:
    """Parse the invoice text (fixture lines already stripped). Missing values are None."""
    fuel_match = re.search(
        r"^Fuel surcharge \((\d+(?:\.\d+)?)%\)\s+\$?([\d,]+\.\d{2})\s*$",
        text,
        flags=re.MULTILINE,
    )
    return {
        "carrier_name": _carrier_name(text),
        "ein": _search(r"EIN:\s*(\d{2}-\d{7})", text),
        "invoice_no": _search(r"Invoice Number:\s*(\S+)", text),
        "invoice_date": _invoice_date(text),
        "load_id": _search(r"Load ID:\s*(LD-\d+)", text),
        "bol_number": _search(r"BOL:\s*(BOL-\d+)", text),
        "lane": _search(r"Lane:\s*([^\n]+)", text) or None,
        "service_date": _search(r"Service date:\s*(\d{4}-\d{2}-\d{2})", text),
        "linehaul_usd": _money_line("Linehaul", text),
        "fuel_usd": money_str(parse_money(fuel_match.group(2))) if fuel_match else None,
        "detention_usd": _money_line("Detention", text),
        "other_accessorials_usd": _money_line("Other accessorials", text),
        "total_usd": _money_line("Invoice total", text),
    }
