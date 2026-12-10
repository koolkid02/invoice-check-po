"""FastAPI app: upload, run, status, dashboard, review and decision routes.

Serves web/dist (the built React UI) when it exists, with an SPA fallback for non-API GET paths.
Bind to 127.0.0.1 in the documented run command.
"""

import logging
import sqlite3
import uuid
from contextlib import asynccontextmanager
from typing import Iterator

from fastapi import BackgroundTasks, Depends, FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import pipeline
from app.config import REPO_ROOT, data_dir, database_path, load_thresholds, upload_dir
from app.db import connect, init_schema
from app.pdf_review import served_pdf

class PurchaseOrderCreate(BaseModel):
    load_id: str
    carrier_id: str
    bol_number: str
    rate_confirmation_id: str
    agreed_linehaul_usd: float
    fuel_surcharge_applicable: bool
    pickup_date: str
    lane: str

log = logging.getLogger(__name__)

# Fail fast when DATABASE_URL is not a sqlite:/// URL. The error never echoes the URL.
database_path()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    data_dir().mkdir(parents=True, exist_ok=True)
    upload_dir().mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        init_schema(conn)
        conn.commit()
    finally:
        conn.close()
    yield


app = FastAPI(title="Freight invoice check", lifespan=lifespan)


def get_conn() -> Iterator[sqlite3.Connection]:
    """One connection per request, closed when the request ends."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


@app.exception_handler(pipeline.PipelineError)
async def _pipeline_error(_request, exc: pipeline.PipelineError):
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code)


@app.exception_handler(Exception)
async def _unhandled_error(_request, exc: Exception):
    log.exception("Unhandled error", exc_info=exc)
    return JSONResponse({"detail": "Something went wrong on our side."}, status_code=500)


def _valid_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


class DecisionIn(BaseModel):
    decision: str
    reason: str | None = None


class InfoRequestIn(BaseModel):
    message: str


@app.post("/api/upload/{token}")
def upload(token: str, file: UploadFile = File(...), conn: sqlite3.Connection = Depends(get_conn)):
    thresholds = load_thresholds()
    file.file.seek(0)
    data = file.file.read(thresholds["max_upload_bytes"] + 1)
    return pipeline.ingest(conn, token, file.filename or "", data, thresholds)


@app.post("/api/run/{doc_id}", status_code=202)
def start_run(doc_id: str, background: BackgroundTasks,
              conn: sqlite3.Connection = Depends(get_conn)):
    if not _valid_uuid(doc_id) or pipeline.get_invoice(conn, doc_id) is None:
        raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
    background.add_task(pipeline.run_invoice, doc_id)
    return {"status": "started"}


@app.get("/api/upload/{token}/status/{doc_id}")
def upload_status(token: str, doc_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    view = pipeline.status_view(conn, token, doc_id)
    if view is None:
        raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
    return view


@app.get("/api/upload/{token}/invoices")
def carrier_invoices(token: str, conn: sqlite3.Connection = Depends(get_conn)):
    rows = pipeline.carrier_invoices(conn, token)
    if rows is None:
        raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
    return rows


@app.get("/api/invoices")
def list_invoices(conn: sqlite3.Connection = Depends(get_conn)):
    return pipeline.list_invoices(conn)

@app.get("/api/purchase-orders")
def list_purchase_orders(conn: sqlite3.Connection = Depends(get_conn)):
    rows = conn.execute(
        """
        SELECT
            load_id,
            carrier_id,
            bol_number,
            rate_confirmation_id,
            agreed_linehaul_usd,
            fuel_surcharge_applicable,
            fsc_basis,
            allowed_accessorials,
            pickup_date,
            lane,
            status
        FROM purchase_orders
        ORDER BY pickup_date DESC, load_id
        """
    ).fetchall()

    return [dict(row) for row in rows]

@app.post("/api/purchase-orders")
def create_purchase_order(
    order: PurchaseOrderCreate,
    conn: sqlite3.Connection = Depends(get_conn),
):
    carrier = conn.execute(
        "SELECT carrier_id FROM carriers WHERE carrier_id = ?",
        (order.carrier_id,),
    ).fetchone()

    if carrier is None:
        raise pipeline.PipelineError(400, "Carrier does not exist.")

    existing = conn.execute(
        "SELECT load_id FROM purchase_orders WHERE load_id = ?",
        (order.load_id,),
    ).fetchone()

    if existing:
        raise pipeline.PipelineError(409, "This PO / Load ID already exists.")

    conn.execute(
        """
        INSERT INTO purchase_orders (
            load_id,
            carrier_id,
            bol_number,
            rate_confirmation_id,
            agreed_linehaul_usd,
            fuel_surcharge_applicable,
            fsc_basis,
            pickup_date,
            lane,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
        """,
        (
            order.load_id,
            order.carrier_id,
            order.bol_number,
            order.rate_confirmation_id,
            order.agreed_linehaul_usd,
            int(order.fuel_surcharge_applicable),
            "linehaul",
            order.pickup_date,
            order.lane,
        ),
    )

    conn.commit()

    return {"message": "Purchase order created successfully."}

@app.get("/api/invoices/{doc_id}")
def get_invoice(doc_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    view = pipeline.get_invoice(conn, doc_id)
    if view is None:
        raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
    return view


@app.get("/api/invoices/{doc_id}/pdf")
def invoice_pdf(doc_id: str, conn: sqlite3.Connection = Depends(get_conn)):
    path = pipeline.pdf_path(conn, doc_id)
    if path is None or not path.is_file():
        raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
    # The review page gets the fixture-stripped copy. Never the original when the copy is unverified.
    served = served_pdf(path, load_thresholds()["max_pages"])
    if served is None:
        raise pipeline.PipelineError(
            503, "The PDF preview is not available right now. The extracted fields are still shown.",
        )
    return FileResponse(
        served,
        media_type="application/pdf",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.post("/api/invoices/{doc_id}/decision")
def decide_invoice(doc_id: str, body: DecisionIn, conn: sqlite3.Connection = Depends(get_conn)):
    return pipeline.decide(conn, doc_id, body.decision, body.reason)


@app.post("/api/invoices/{doc_id}/info-request")
def send_info_request(doc_id: str, body: InfoRequestIn, conn: sqlite3.Connection = Depends(get_conn)):
    return pipeline.send_info_request(conn, doc_id, body.message)


# ---------------------------------------------------------------- built UI (optional)

DIST_DIR = REPO_ROOT / "web" / "dist"
if DIST_DIR.is_dir():
    if (DIST_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=DIST_DIR / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise pipeline.PipelineError(404, pipeline.NOT_FOUND)
        root = DIST_DIR.resolve()
        candidate = (DIST_DIR / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(DIST_DIR / "index.html")
