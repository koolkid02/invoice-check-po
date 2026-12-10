"""Pipeline: ingest an upload, run the checks with a live run_log, record a decision, and query helpers.

Each stage writes a run_log row before and after it runs, so the carrier page and the review page
can show progress. Every check is wrapped so an error becomes a visible "review", never a silent pass.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from app import checks as ch
from app import info_request as ir
from app import llm_extract
from app.config import load_thresholds, upload_dir
from app.db import connect
from app.extract import money_str, parse_fields, read_pdf, strip_fixture_lines

log = logging.getLogger(__name__)

NOT_FOUND = "Not found"
MAX_MESSAGE_LENGTH = 1000
NOT_NEEDED_TEXT = "This invoice does not need more information right now."
ALREADY_SENT_TEXT = "The message was already sent to the carrier."
BLANK_MESSAGE_TEXT = "Please write the message to the carrier."
PDF_MAGIC = b"%PDF-"
MAX_REASON_LENGTH = 500
MAX_FILE_NAME_LENGTH = 120
CHECK_FAILED_DETAIL = "Could not run this check. A person must check it."
ABORT_DETAIL = "Could not finish this step. A person must check it."

# (seq, stage, label). C5 does not appear (D-02). Rows from before the AI stage keep their numbers.
STAGES = (
    (1, "ingest", "Upload received"),
    (2, "extract", "Read the PDF"),
    (3, "AI", "Reading invoice (AI)"),
    (4, "C1", "Required fields found"),
    (5, "C2", "Carrier on the approved list"),
    (6, "C3", "Match load to carrier"),
    (7, "C4", "Not billed before"),
    (8, "C6", "Cumulative linehaul within rate confirmation"),
    (9, "C7", "Fuel surcharge matches schedule"),
    (10, "C8", "Invoice line items add up to total"),
    (11, "C9", "Under approval limit"),
    (12, "recommend", "Recommendation"),
)
SEQ = {stage: seq for seq, stage, _label in STAGES}
STAGE_LABEL = {stage: label for _seq, stage, label in STAGES}

EXTRACT_FAILURE_TEXT = {
    "no_text": (
        "We could not find any readable text in this PDF. It may be a scan or a picture. "
        "A person needs to read it."
    ),
    "unreadable": "This file could not be opened as a PDF. A person needs to read it.",
}


class PipelineError(Exception):
    """Maps to an HTTP status in main.py. message is safe to show to the client."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _reference(doc_id: str) -> str:
    return f"INV-{doc_id[:8].upper()}"


def _to_dec(value) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _clean_file_name(raw: str) -> str:
    cleaned = "".join(c for c in (raw or "") if unicodedata.category(c) != "Cc").strip()
    return (cleaned or "invoice.pdf")[:MAX_FILE_NAME_LENGTH]


def _week_start(iso_date: str) -> str:
    day = date.fromisoformat(iso_date)
    return (day - timedelta(days=day.weekday())).isoformat()


def _set_stage(conn: sqlite3.Connection, doc_id: str, seq: int, *,
               status: str, result: str | None = None, detail: str | None = None,
               payload: str | None = None) -> None:
    conn.execute(
        "UPDATE run_log SET status = ?, result = ?, detail = ?, updated_at = ?, payload = ? "
        "WHERE invoice_id = ? AND seq = ?",
        (status, result, detail, _now(), payload, doc_id, seq),
    )


def _done_status(result: str) -> str:
    return "skipped" if result == ch.SKIP else "done"


# ---------------------------------------------------------------- ingest

def ingest(conn: sqlite3.Connection, token: str, raw_file_name: str,
           data: bytes, thresholds: dict | None = None) -> dict:
    thresholds = thresholds or load_thresholds()
    if len(data) > thresholds["max_upload_bytes"]:
        raise PipelineError(413, "That file is over 4 MB. Please send a smaller PDF.")
    if not data.startswith(PDF_MAGIC):
        raise PipelineError(415, "That file isn't a PDF. Please choose a PDF of your invoice.")
    carrier = conn.execute(
        "SELECT carrier_id FROM carriers WHERE upload_token = ?", (token,)
    ).fetchone()
    if carrier is None:
        raise PipelineError(404, NOT_FOUND)

    doc_id = str(uuid.uuid4())
    reference = _reference(doc_id)
    target_dir = upload_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    stored = target_dir / f"{uuid.uuid4()}.pdf"
    stored.write_bytes(data)

    now = _now()
    conn.execute(
        "INSERT INTO invoices (id, carrier_id, file_path, file_name, file_sha256, agent_outcome, "
        "final_status, created_at) VALUES (?, ?, ?, ?, ?, NULL, 'pending', ?)",
        (doc_id, carrier["carrier_id"], str(stored), _clean_file_name(raw_file_name),
         hashlib.sha256(data).hexdigest(), now),
    )
    for seq, stage, label in STAGES:
        conn.execute(
            "INSERT INTO run_log (invoice_id, seq, stage, label, status, updated_at) "
            "VALUES (?, ?, ?, ?, 'pending', ?)",
            (doc_id, seq, stage, label, now),
        )
    _set_stage(conn, doc_id, SEQ["ingest"], status="done", result="pass",
               detail=f"PDF received and saved as reference {reference}")
    conn.commit()
    return {"doc_id": doc_id, "reference": reference}


# ---------------------------------------------------------------- run

def _run_check(conn, doc_id, check_id, delay, compute):
    seq = SEQ[check_id]
    _set_stage(conn, doc_id, seq, status="running")
    conn.commit()
    time.sleep(delay)
    try:
        check = compute()
    except Exception:
        log.exception("Check %s failed for invoice %s", check_id, doc_id)
        check = {"id": check_id, "result": ch.REVIEW, "detail": CHECK_FAILED_DETAIL}
    _set_stage(conn, doc_id, seq, status=_done_status(check["result"]),
               result=check["result"], detail=check["detail"])
    conn.commit()
    return check


def _skip_check(conn, doc_id, check_id, detail):
    _set_stage(conn, doc_id, SEQ[check_id], status="skipped", result=ch.SKIP, detail=detail)
    conn.commit()
    return {"id": check_id, "result": ch.SKIP, "detail": detail}


def _fail_extract(conn, doc_id, error: str, max_pages: int) -> None:
    if error == "too_many_pages":
        detail = f"This PDF has more than {max_pages} pages. A person needs to read it."
    else:
        detail = EXTRACT_FAILURE_TEXT[error]
    _set_stage(conn, doc_id, SEQ["extract"], status="failed", result=ch.REVIEW, detail=detail)
    for seq in range(SEQ["AI"], SEQ["C9"] + 1):
        _set_stage(conn, doc_id, seq, status="skipped", result=ch.SKIP,
                   detail="Not run: the PDF could not be read")
    _set_stage(conn, doc_id, SEQ["recommend"], status="done", result="review",
               detail="Needs a closer look: the PDF could not be read.")
    draft = ir.template_message(ir.triggers_for([], {}, error, [], "review"))
    conn.execute(
        "UPDATE invoices SET agent_outcome = 'review', final_status = 'needs_info', "
        "info_request_draft = ? WHERE id = ?",
        (draft, doc_id),
    )
    conn.commit()


def _recommendation_detail(outcome: str, reasons: list[dict]) -> str:
    if outcome == "approve":
        return "Looks good: every check passed."
    prefix = "Problems found: " if outcome == "reject" else "Needs a closer look: "
    parts = [f"{STAGE_LABEL[r['id']]}. {r['detail']}" for r in reasons]
    return prefix + " ".join(parts)


def _prior_invoices(conn, doc_id, invoice_no, load_id) -> list[dict]:
    rows = conn.execute(
        "SELECT id FROM invoices WHERE invoice_no = ? AND load_id = ? AND id != ?",
        (invoice_no, load_id, doc_id),
    ).fetchall()
    return [dict(r) for r in rows]


def _prior_load_invoices(conn, doc_id: str, carrier_id: str, load_id: str) -> list[dict]:
    """Other non-rejected invoices for this load, including unresolved invoices."""
    rows = conn.execute(
        "SELECT id, linehaul_usd, final_status FROM invoices "
        "WHERE carrier_id = ? AND load_id = ? AND id != ? AND final_status != 'rejected'",
        (carrier_id, load_id, doc_id),
    ).fetchall()
    return [dict(r) for r in rows]


def _file_sha256(conn, doc_id: str, file_path: str) -> str:
    """Stored hash from ingest. Rows from before the AI stage have none, so hash the stored file."""
    row = conn.execute("SELECT file_sha256 FROM invoices WHERE id = ?", (doc_id,)).fetchone()
    if row is not None and row["file_sha256"]:
        return row["file_sha256"]
    digest = hashlib.sha256(Path(file_path).read_bytes()).hexdigest()
    conn.execute("UPDATE invoices SET file_sha256 = ? WHERE id = ?", (digest, doc_id))
    return digest


def _run_ai_stage(conn, doc_id: str, file_path: str, clean_text: str,
                  rule_fields: dict, thresholds: dict, delay: float) -> dict:
    """Reading invoice (AI) stage. Never raises: any failure becomes a skipped stage."""
    _set_stage(conn, doc_id, SEQ["AI"], status="running")
    conn.commit()
    time.sleep(delay)
    try:
        sha = _file_sha256(conn, doc_id, file_path)
        resolved = llm_extract.read_and_resolve(conn, sha, clean_text, rule_fields, thresholds)
    except Exception as exc:
        log.warning("AI reader failed for invoice %s with %s", doc_id, type(exc).__name__)
        resolved = llm_extract.unavailable(rule_fields, "the AI reader hit an unexpected error")
    gate = resolved["gate"]
    _set_stage(conn, doc_id, SEQ["AI"], status=_done_status(gate["result"]),
               result=gate["result"], detail=gate["detail"],
               payload=json.dumps(resolved["payload"]))
    conn.commit()
    return resolved


def _execute_run(conn, doc_id: str, thresholds: dict, delay: float) -> None:
    row = conn.execute(
        "SELECT i.file_path, i.carrier_id FROM invoices i WHERE i.id = ?", (doc_id,)
    ).fetchone()
    link_carrier = dict(
        conn.execute("SELECT * FROM carriers WHERE carrier_id = ?", (row["carrier_id"],)).fetchone()
    )
    carriers = [dict(r) for r in conn.execute("SELECT * FROM carriers")]
    loads = [dict(r) for r in conn.execute(
    "SELECT * FROM purchase_orders WHERE carrier_id = ?",
    (link_carrier["carrier_id"],)
)]
    # Extract
    time.sleep(delay)
    text, error = read_pdf(row["file_path"], thresholds["max_pages"])
    if error is not None:
        _fail_extract(conn, doc_id, error, thresholds["max_pages"])
        return
    clean = strip_fixture_lines(text)
    rule_fields = parse_fields(clean)
    found = sum(1 for value in rule_fields.values() if value)
    _set_stage(conn, doc_id, SEQ["extract"], status="done", result=ch.PASS,
               detail=f"Read {found} fields from the PDF.")
    conn.commit()

    # AI reader (seq 3). Its resolved fields replace the standard reader output below.
    resolved = _run_ai_stage(conn, doc_id, row["file_path"], clean, rule_fields, thresholds, delay)
    fields = resolved["fields"]
    gate = resolved["gate"]

    results: list[dict] = []
    matched: dict | None = None

    # C1
    c1 = _run_check(conn, doc_id, "C1", delay, lambda: ch.c1_required_fields(fields))
    results.append(c1)

    # C2
    results.append(_run_check(
        conn, doc_id, "C2", delay,
        lambda: ch.c2_carrier(fields, link_carrier, carriers),
    ))

    # C3 (skipped when C1 did not pass)
    if c1["result"] != ch.PASS:
        results.append(_skip_check(conn, doc_id, "C3", "Not run: required fields are missing"))
    else:
        def compute_c3():
            nonlocal matched
            check, matched = ch.c3_load_match(fields, link_carrier["carrier_id"], loads)
            return check
        results.append(_run_check(conn, doc_id, "C3", delay, compute_c3))

    load_id = matched["load_id"] if matched else None
    no_load = "Not run: no single load was matched"

    # C4
    if load_id is None:
        results.append(_skip_check(conn, doc_id, "C4", no_load))
    else:
        results.append(_run_check(
            conn, doc_id, "C4", delay,
            lambda: ch.c4_duplicate(
                fields, load_id,
                _prior_invoices(conn, doc_id, fields.get("invoice_no"), load_id),
            ),
        ))

    linehaul = _to_dec(fields.get("linehaul_usd"))
    fuel = _to_dec(fields.get("fuel_usd"))
    detention = _to_dec(fields.get("detention_usd"))
    other = _to_dec(fields.get("other_accessorials_usd"))
    tax = _to_dec(fields.get("tax_usd"))
    discount = _to_dec(fields.get("discount_usd"))
    lumper = _to_dec(fields.get("lumper_usd"))
    toll = _to_dec(fields.get("toll_usd"))
    stop_off = _to_dec(fields.get("stop_off_usd"))
    total = _to_dec(fields.get("total_usd"))

    # C6
    if load_id is None:
        results.append(_skip_check(conn, doc_id, "C6", no_load))
    else:
        agreed = _to_dec(matched["agreed_linehaul_usd"])
        prior_load_rows = _prior_load_invoices(
            conn, doc_id, link_carrier["carrier_id"], load_id
        )
        prior_linehaul = sum(
            (_to_dec(item.get("linehaul_usd")) or Decimal("0"))
            for item in prior_load_rows
        )
        unresolved_prior = any(
            item["final_status"] in ("pending", "needs_info")
            for item in prior_load_rows
        )
        results.append(_run_check(
            conn, doc_id, "C6", delay,
            lambda: ch.c6_linehaul(
                linehaul, agreed, thresholds,
                prior_linehaul=prior_linehaul,
                unresolved_prior=unresolved_prior,
            ),
        ))

    # C7: fuel week from the load pickup date, else the invoice service date
        # C7: Fuel surcharge verification
    if matched is None:
        results.append(
            _skip_check(conn, doc_id, "C7", no_load)
        )
    else:
        def compute_c7():
            raw_applicable = matched.get("fuel_surcharge_applicable")

            if raw_applicable is None:
                return {
                    "id": "C7",
                    "result": ch.REVIEW,
                    "detail": "FSC applicability is not configured for this load.",
                }

            fuel_applicable = bool(raw_applicable)

            # No schedule lookup is needed if FSC does not apply.
            if not fuel_applicable:
                rate = None
            else:
                pickup_date = matched.get("pickup_date")

                if not pickup_date:
                    return {
                        "id": "C7",
                        "result": ch.REVIEW,
                        "detail": "The matched load has no pickup date.",
                    }

                week = _week_start(pickup_date)

                # Only use a carrier-specific contractual schedule.
                # Do not silently fall back to the illustrative global rate.
                fsc = conn.execute(
                    """
                    SELECT carrier_id,pickup_week,rate_percent
                    FROM fsc_schedules
                    WHERE carrier_id = ?
                    AND pickup_week = ?
                    """,
                    (matched["carrier_id"], week),
                ).fetchone()

                rate = _to_dec(fsc["rate_percent"]) if fsc else None

            invoice_linehaul = linehaul

            return ch.c7_fsc(
                agreed_linehaul=invoice_linehaul,
                fuel=fuel,
                rate_percent=rate,
                fuel_surcharge_applicable=fuel_applicable,
                fsc_basis=matched.get("fsc_basis"),
                thresholds=thresholds,
            )

        results.append(
            _run_check(conn, doc_id, "C7", delay, compute_c7)
        )

    # C8 and C9 always run
    results.append(_run_check(
        conn, doc_id, "C8", delay,
        lambda: ch.c8_totals(linehaul=linehaul,fuel=fuel,total=total,thresholds=thresholds,detention=detention,other=other,tax=tax,discount=discount,lumper=lumper,toll=toll,stop_off=stop_off)
    ))
    results.append(_run_check(
        conn, doc_id, "C9", delay,
        lambda: ch.c9_limit(total, thresholds),
    ))

    # Recommendation
    _set_stage(conn, doc_id, SEQ["recommend"], status="running")
    conn.commit()
    time.sleep(delay)
    # The AI gate is an input to the recommendation, not a stored check (D-03).
    outcome, reasons = ch.recommend(results + [gate])
    detail = _recommendation_detail(outcome, reasons)

    # needs_info is set by code only: review outcome with a trigger (D-06).
    candidate_ids: list[str] = []
    if any(c["id"] == "C3" and c["result"] == ch.REVIEW for c in results):
        candidate_ids = ch.candidate_load_ids(fields, link_carrier["carrier_id"], loads)
    triggers = ir.triggers_for(results, fields, None, candidate_ids, outcome)
    draft = ir.draft_message(triggers, thresholds) if triggers else None
    final_status = "needs_info" if triggers else "pending"

    accessorials = None
    if detention is not None and other is not None:
        accessorials = money_str(detention + other)
    extracted = dict(fields)
    extracted["matched_load_id"] = load_id

    conn.execute(
        "UPDATE invoices SET invoice_no = ?, invoice_date = ?, load_id = ?, bol_number = ?, "
        "linehaul_usd = ?, fuel_usd = ?, accessorials_usd = ?, total_usd = ?, "
        "extracted = ?, checks = ?, agent_outcome = ?, final_status = ?, info_request_draft = ? "
        "WHERE id = ?",
        (
            fields.get("invoice_no"),
            fields.get("invoice_date"),
            load_id or fields.get("load_id"),
            fields.get("bol_number"),
            fields.get("linehaul_usd"),
            fields.get("fuel_usd"),
            accessorials,
            fields.get("total_usd"),
            json.dumps(extracted),
            json.dumps(results),
            outcome,
            final_status,
            draft,
            doc_id,
        ),
    )
    _set_stage(conn, doc_id, SEQ["recommend"], status="done", result=outcome, detail=detail)
    conn.commit()


def _abort_run(conn: sqlite3.Connection, doc_id: str) -> None:
    """Safety net: an unexpected error leaves the invoice finished as review, never stuck."""
    try:
        conn.rollback()
        conn.execute(
            "UPDATE run_log SET status = 'failed', result = 'review', detail = ?, updated_at = ? "
            "WHERE invoice_id = ? AND status IN ('pending', 'running')",
            (ABORT_DETAIL, _now(), doc_id),
        )
        conn.execute(
            "UPDATE invoices SET agent_outcome = 'review' WHERE id = ? AND agent_outcome IS NULL",
            (doc_id,),
        )
        conn.commit()
    except Exception:
        log.exception("Could not record the aborted run for invoice %s", doc_id)


def run_invoice(doc_id: str) -> None:
    """Run the pipeline for one invoice. Idempotent: a second call does nothing."""
    thresholds = load_thresholds()
    delay = thresholds["run_step_delay_ms"] / 1000
    conn = connect()
    try:
        claimed = conn.execute(
            "UPDATE run_log SET status = 'running', updated_at = ? "
            "WHERE invoice_id = ? AND seq = 2 AND status = 'pending'",
            (_now(), doc_id),
        ).rowcount
        conn.commit()
        if claimed == 0:
            return
        try:
            _execute_run(conn, doc_id, thresholds, delay)
        except Exception:
            log.exception("Run failed for invoice %s", doc_id)
            _abort_run(conn, doc_id)
    finally:
        conn.close()


# ---------------------------------------------------------------- decision

def decide(conn: sqlite3.Connection, doc_id: str, decision: str, reason: str | None) -> dict:
    if decision not in ("approve", "reject", "needs_info"):
        raise PipelineError(400, "Invalid decision.")
    row = conn.execute(
        "SELECT agent_outcome, final_status FROM invoices WHERE id = ?", (doc_id,)
    ).fetchone()
    if row is None:
        raise PipelineError(404, NOT_FOUND)
    outcome = row["agent_outcome"]
    if outcome is None:
        raise PipelineError(409, "This check is still running. Wait for it to finish, then decide.")
    if row["final_status"] in ("approved", "rejected"):
        raise PipelineError(409, "This invoice already has a decision.")

    reason_text = (reason or "").strip()[:MAX_REASON_LENGTH]
    override = (decision == "approve" and outcome != "approve") or (
        decision == "reject" and outcome != "reject"
    )
    if override and not reason_text:
        raise PipelineError(400, "Please write a reason for overriding the recommendation.")

    if decision == "needs_info":
        final_status = "needs_info"
    else:
        final_status = "approved" if decision == "approve" else "rejected"
    updated = conn.execute(
        "UPDATE invoices SET final_status = ?, reviewer_note = ? "
        "WHERE id = ? AND final_status IN ('pending', 'needs_info')",
        (final_status, reason_text or None, doc_id),
    ).rowcount
    if updated == 0:
        conn.rollback()
        raise PipelineError(409, "This invoice already has a decision.")
    conn.commit()
    return get_invoice(conn, doc_id)


def send_info_request(conn: sqlite3.Connection, doc_id: str, message: str | None) -> dict:
    """Reviewer sends the carrier message. Only once, only when the invoice needs more information."""
    row = conn.execute(
        "SELECT final_status, info_request_sent_at FROM invoices WHERE id = ?", (doc_id,)
    ).fetchone()
    if row is None:
        raise PipelineError(404, NOT_FOUND)
    if row["final_status"] != "needs_info":
        raise PipelineError(409, NOT_NEEDED_TEXT)
    if row["info_request_sent_at"]:
        raise PipelineError(409, ALREADY_SENT_TEXT)
    text = (message or "").strip()
    if not text:
        raise PipelineError(400, BLANK_MESSAGE_TEXT)
    text = text[:MAX_MESSAGE_LENGTH]
    updated = conn.execute(
        "UPDATE invoices SET info_request_message = ?, info_request_sent_at = ? "
        "WHERE id = ? AND final_status = 'needs_info' AND info_request_sent_at IS NULL",
        (text, _now(), doc_id),
    ).rowcount
    if updated == 0:
        conn.rollback()
        raise PipelineError(409, ALREADY_SENT_TEXT)
    conn.commit()
    return get_invoice(conn, doc_id)


# ---------------------------------------------------------------- queries

def _failed_rules(checks: list[dict]) -> list[str]:
    """Reject-result rule names; when there are none, review-result rule names."""
    rejects = [c for c in checks if c.get("result") == ch.REJECT]
    chosen = rejects or [c for c in checks if c.get("result") == ch.REVIEW]
    return [ch.rule_name(c) for c in chosen]


def _parsed_checks(raw: str | None) -> list[dict]:
    return json.loads(raw) if raw else []

def _stage_rows(conn: sqlite3.Connection, doc_id: str, *, with_payload: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT seq, stage, label, status, result, detail, payload FROM run_log "
        "WHERE invoice_id = ? ORDER BY seq",
        (doc_id,),
    ).fetchall()
    out = []
    for row in rows:
        stage = dict(row)
        raw_payload = stage.pop("payload")
        if with_payload:
            stage["payload"] = json.loads(raw_payload) if raw_payload else None
        out.append(stage)
    return out


def status_view(conn: sqlite3.Connection, token: str, doc_id: str) -> dict | None:
    """Carrier-facing view. Returns None unless the invoice belongs to the carrier for this token."""
    row = conn.execute(
        "SELECT i.id, i.file_name, i.agent_outcome, i.final_status, i.checks, "
        "i.info_request_message, i.info_request_sent_at FROM invoices i "
        "JOIN carriers c ON c.carrier_id = i.carrier_id "
        "WHERE i.id = ? AND c.upload_token = ?",
        (doc_id, token),
    ).fetchone()
    if row is None:
        return None
    sent = row["info_request_sent_at"]
    rejected = row["final_status"] == "rejected"
    return {
        "doc_id": row["id"],
        "reference": _reference(row["id"]),
        "file_name": row["file_name"],
        "finished": row["agent_outcome"] is not None,
        "agent_outcome": row["agent_outcome"],
        "final_status": row["final_status"],
        "info_request": (
            {"message": row["info_request_message"], "sent_at": sent} if sent else None
        ),
        "failed_rules": _failed_rules(_parsed_checks(row["checks"])) if rejected else [],
        "stages": _stage_rows(conn, doc_id),
    }


def carrier_invoices(conn: sqlite3.Connection, token: str) -> list[dict] | None:
    """All invoices for the carrier behind this token, newest first. None for an unknown token."""
    carrier = conn.execute(
        "SELECT carrier_id FROM carriers WHERE upload_token = ?", (token,)
    ).fetchone()
    if carrier is None:
        return None
    ids = conn.execute(
        "SELECT id FROM invoices WHERE carrier_id = ? ORDER BY created_at DESC",
        (carrier["carrier_id"],),
    ).fetchall()
    views = [status_view(conn, token, r["id"]) for r in ids]
    return [v for v in views if v is not None]


def _run_state(agent_outcome: str | None, stages: list[dict]) -> str:
    if agent_outcome is not None:
        return "finished"
    intake = next((s for s in stages if s["seq"] == SEQ["extract"]), None)
    if intake is None or intake["status"] == "pending":
        return "received"
    return "checking"


def _headline(stages: list[dict], finished: bool) -> str:
    for stage in stages:
        if stage["stage"] == "recommend":
            continue
        if stage["result"] in (ch.REVIEW, ch.REJECT):
            return stage["detail"]
    if finished:
        return "All checks passed"
    return "Waiting for the first check"


def list_invoices(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT i.id, i.file_name, i.invoice_no, i.total_usd, i.agent_outcome, i.final_status, "
        "i.created_at, c.name AS carrier_name FROM invoices i "
        "JOIN carriers c ON c.carrier_id = i.carrier_id ORDER BY i.created_at DESC"
    ).fetchall()
    out = []
    for row in rows:
        stages = _stage_rows(conn, row["id"])
        finished = row["agent_outcome"] is not None
        out.append({
            "id": row["id"],
            "reference": _reference(row["id"]),
            "file_name": row["file_name"],
            "carrier_name": row["carrier_name"],
            "invoice_no": row["invoice_no"],
            "total_usd": row["total_usd"],
            "agent_outcome": row["agent_outcome"],
            "final_status": row["final_status"],
            "run_state": _run_state(row["agent_outcome"], stages),
            "headline": _headline(stages, finished),
            "created_at": row["created_at"],
        })
    return out


def get_invoice(conn: sqlite3.Connection, doc_id: str) -> dict | None:
    """Full reviewer payload. Never includes the stored file path."""
    row = conn.execute(
        "SELECT i.*, c.name AS carrier_name FROM invoices i "
        "JOIN carriers c ON c.carrier_id = i.carrier_id WHERE i.id = ?",
        (doc_id,),
    ).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "reference": _reference(row["id"]),
        "file_name": row["file_name"],
        "carrier_name": row["carrier_name"],
        "created_at": row["created_at"],
        "invoice_no": row["invoice_no"],
        "invoice_date": row["invoice_date"],
        "load_id": row["load_id"],
        "bol_number": row["bol_number"],
        "linehaul_usd": row["linehaul_usd"],
        "fuel_usd": row["fuel_usd"],
        "accessorials_usd": row["accessorials_usd"],
        "total_usd": row["total_usd"],
        "extracted": json.loads(row["extracted"]) if row["extracted"] else None,
        "checks": json.loads(row["checks"]) if row["checks"] else [],
        "stages": _stage_rows(conn, doc_id, with_payload=True),
        "agent_outcome": row["agent_outcome"],
        "finished": row["agent_outcome"] is not None,
        "final_status": row["final_status"],
        "reviewer_note": row["reviewer_note"],
        "info_request_draft": row["info_request_draft"],
        "info_request_message": row["info_request_message"],
        "info_request_sent_at": row["info_request_sent_at"],
        "failed_rules": _failed_rules(json.loads(row["checks"]) if row["checks"] else []),
        "has_pdf": Path(row["file_path"]).is_file(),
    }


def pdf_path(conn: sqlite3.Connection, doc_id: str) -> Path | None:
    row = conn.execute("SELECT file_path FROM invoices WHERE id = ?", (doc_id,)).fetchone()
    return Path(row["file_path"]) if row else None
