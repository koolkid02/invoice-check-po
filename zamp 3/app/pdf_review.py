"""Fixture-stripped review copy of a stored PDF (Q27-02, D-08).

The original stored file is only ever read. When it carries the fixture marker, a separate copy named
<stem>.review.pdf is written next to it. The copy is built by editing the text-show operators in the
page content streams, then verified before it is moved into place. If verification fails, nothing is
served: served_pdf returns None and the endpoint answers 503.

Log messages never include PDF text, only check names and exception class names.
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

from app.extract import FIXTURE_MARKER, read_pdf

log = logging.getLogger(__name__)

REVIEW_SUFFIX = ".review.pdf"
TEXT_SHOW_OPERATORS = (b"Tj", b"TJ", b"'", b'"')


def _normal(line: str) -> str:
    return " ".join(line.split())


def _commentary_lines(text: str) -> list[str]:
    """The single line directly after each marker line, the same rule as strip_fixture_lines."""
    lines = text.split("\n")
    found: list[str] = []
    for index, line in enumerate(lines):
        if FIXTURE_MARKER in line and index + 1 < len(lines):
            commentary = _normal(lines[index + 1])
            if commentary and FIXTURE_MARKER not in lines[index + 1]:
                found.append(commentary)
    return found


def _string_text(operand) -> str:
    if isinstance(operand, bytes):
        return operand.decode("latin-1")
    return str(operand)


def _is_string(operand) -> bool:
    # pypdf's TextStringObject subclasses str and ByteStringObject subclasses bytes.
    return isinstance(operand, (str, bytes))


def _operand_texts(operator: bytes, operands: list) -> list[str]:
    """Decoded text of the string operands of one text-show operator."""
    if operator == b"TJ":
        return [_string_text(e) for e in operands[0] if _is_string(e)]
    if operator == b'"':
        return [_string_text(operands[-1])]
    return [_string_text(operands[0])]


def _is_fixture_text(decoded: str, commentary: list[str]) -> bool:
    normal = _normal(decoded)
    if FIXTURE_MARKER in decoded:
        return True
    return bool(normal) and normal in commentary


def _blank_operands(operator: bytes, operands: list, empty) -> list:
    """Same operator, same operand shape, every string operand replaced by an empty string."""
    if operator == b"TJ":
        return [[empty("") if _is_string(e) else e for e in operands[0]]]
    if operator == b'"':
        return list(operands[:-1]) + [empty("")]
    return [empty("")]


def _strip_page(page, commentary: list[str]) -> int:
    """Blank every fixture text operator on one page. Returns how many were blanked."""
    from pypdf.generic import TextStringObject

    content = page.get_contents()
    if content is None:
        return 0
    operations = content.operations
    blanked = 0
    for index, (operands, operator) in enumerate(operations):
        if operator not in TEXT_SHOW_OPERATORS or not operands:
            continue
        if not any(_is_fixture_text(t, commentary) for t in _operand_texts(operator, operands)):
            continue
        operations[index] = (_blank_operands(operator, list(operands), TextStringObject), operator)
        blanked += 1
    if blanked:
        page.replace_contents(content)
    return blanked


def _discard(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.warning("Could not remove a temporary review copy")


def _verification_failure(copy_path: Path, original_text: str, commentary: list[str],
                          max_pages: int) -> str | None:
    """Return the name of the first failed check, or None when the copy is verified."""
    from pypdf import PdfReader

    copy_text, error = read_pdf(copy_path, max_pages)
    if error is not None:
        return "copy_unreadable"
    copy_lines = {_normal(line) for line in copy_text.split("\n")}
    if FIXTURE_MARKER in copy_text:
        return "marker_present"
    if any(c in copy_lines for c in commentary):
        return "commentary_present"

    original_lines = [_normal(line) for line in original_text.split("\n")]
    for line in original_lines:
        if not line or FIXTURE_MARKER in line or line in commentary:
            continue
        if line not in copy_lines:
            return "other_line_missing"

    with open(copy_path, "rb") as handle:
        reader = PdfReader(handle)
        own_text = " ".join(_normal(page.extract_text() or "") for page in reader.pages)
        if FIXTURE_MARKER in own_text:
            return "pypdf_marker_present"
        if any(c in own_text for c in commentary):
            return "pypdf_commentary_present"
        for value in (reader.metadata or {}).values():
            if FIXTURE_MARKER in str(value):
                return "metadata_marker_present"
    return None


def _build_verified_copy(source: Path, target: Path, original_text: str,
                         max_pages: int) -> Path | None:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        log.warning("Review copy unavailable: %s", type(exc).__name__)
        return None

    temp = source.parent / f"{uuid.uuid4()}.review-tmp.pdf"
    commentary = _commentary_lines(original_text)
    try:
        with open(source, "rb") as handle:
            writer = PdfWriter(clone_from=PdfReader(handle))
        for page in writer.pages:
            _strip_page(page, commentary)
        with open(temp, "wb") as out:
            writer.write(out)
        failed = _verification_failure(temp, original_text, commentary, max_pages)
        if failed is not None:
            log.warning("Review copy not served: check %s failed", failed)
            _discard(temp)
            return None
        os.replace(temp, target)
        return target
    except Exception as exc:
        log.warning("Review copy failed with %s", type(exc).__name__)
        _discard(temp)
        return None


def served_pdf(source: Path | str, max_pages: int) -> Path | None:
    """Path to the PDF the review page may show, or None when no verified copy can be served.

    No text: the source (no text means no marker). Unreadable or too many pages: None.
    No marker: the source. Marker present: the verified .review.pdf copy, or None.
    """
    source = Path(source)
    text, error = read_pdf(source, max_pages)
    if error == "no_text":
        return source
    if error is not None:
        log.warning("Review copy not served: the source could not be read (%s)", error)
        return None
    if FIXTURE_MARKER not in text:
        return source
    target = source.with_name(source.stem + REVIEW_SUFFIX)
    if target.is_file():
        return target
    return _build_verified_copy(source, target, text, max_pages)
