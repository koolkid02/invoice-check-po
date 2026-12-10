"""Minimal PDF writer for the edge-case samples and tests.

Run once to produce the committed samples:
    cd /Users/yash/zamp && .venv/bin/python -m tests.pdfgen samples/edge
"""

from __future__ import annotations

import sys
from pathlib import Path


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf(content: bytes) -> bytes:
    """Assemble a one-page PDF 1.4 with a Helvetica font and a correct xref table."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_at}\n%%EOF\n"
    ).encode()
    return bytes(out)


def make_pdf(lines: list[str]) -> bytes:
    """One text line per entry, Helvetica 11 pt, starting near the top of the page."""
    ops = [b"BT", b"/F1 11 Tf", b"72 740 Td"]
    for index, line in enumerate(lines):
        if index:
            ops.append(b"0 -14 Td")
        ops.append(f"({_escape(line)}) Tj".encode("latin-1"))
    ops.append(b"ET")
    return _build_pdf(b"\n".join(ops))


def blank_pdf() -> bytes:
    """A single page with no text operators."""
    return _build_pdf(b"")


EDGE_OVER_LIMIT_LINES = [
    "Meridian Freight Carriers LLC",
    "FREIGHT INVOICE",
    "Invoice Number: MFC-2026-1190",
    "Invoice Date: December 9, 2026",
    "EIN: 84-7319264",
    "Load ID: LD-50118 BOL: BOL-50118",
    "Linehaul $4,500.00",
    "Fuel surcharge (32.0%) $1,440.00",
    "Detention $200.00",
    "Other accessorials $0.00",
    "Invoice total $6,140.00",
]

EDGE_NOT_AN_INVOICE_LINES = ["Quarterly newsletter: holiday office schedule"]


def write_edge_samples(directory: Path | str) -> list[Path]:
    """Write exactly three edge-case PDFs into directory and return their paths."""
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "04_edge_over_limit.pdf": make_pdf(EDGE_OVER_LIMIT_LINES),
        "05_edge_unreadable_blank.pdf": blank_pdf(),
        "06_edge_not_an_invoice.pdf": make_pdf(EDGE_NOT_AN_INVOICE_LINES),
    }
    written = []
    for name, payload in files.items():
        path = out_dir / name
        path.write_bytes(payload)
        written.append(path)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m tests.pdfgen <output-directory>")
    for written_path in write_edge_samples(sys.argv[1]):
        print(written_path)
