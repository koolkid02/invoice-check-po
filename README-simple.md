# Freight Invoice Check (simple version)

A carrier uploads a freight invoice PDF. The app reads it, runs a fixed set of checks against the loads and rate confirmations, and recommends **approve**, **review** or **reject**. A person makes the final call.

Everything is in **USD**. This is a take-home demo: three synthetic invoices, not a product.

> Principle: code decides, the person approves, everything is saved.

---

## 1. The workflow (3 steps)

```
 Carrier drops PDF         CHECK                       RECOMMEND
 on upload link     →  1. Read + run checks  →  2. Approve / Review / Reject
        │                       │                          │
   INGEST                    saved to DB               shown to reviewer
```

| Step | What happens | Saved to |
|---|---|---|
| **1. Ingest** | Carrier opens their link (`/u/<token>`) and drops the PDF. The link identifies the carrier, so no login. The PDF text is read and turned into JSON | `invoices` |
| **2. Check** | Match the invoice to a load (by Load ID or BOL), then run the checks in section 2 | `invoices.checks` (JSON) |
| **3. Recommend** | Apply the rule in section 3. The reviewer sees the PDF, the extracted fields and each check, then approves or rejects | `invoices.agent_outcome`, `invoices.final_status` |

If the invoice can't be read or matched cleanly, it goes to **review**. It never guesses.

The agent's recommendation (`agent_outcome`) and the human decision (`final_status`) are stored separately. A recommended approve is not a payment approval.

---

## 2. Checks

Keep these nine. Don't add more until the three demo cases pass.

| # | Check | Pass | Fails with |
|---|---|---|---|
| C1 | Required fields found: carrier name, invoice number, date, total, Load ID, BOL | all found | **review** |
| C2 | Carrier is on the carrier list and active | yes | **reject** |
| C3 | Load exists and belongs to this carrier | yes, exactly one load | **reject** if none; **review** if more than one candidate |
| C4 | Invoice number not already billed against this load | new | **reject** (duplicate) |
| C5 | Invoice total ≤ agreed amount on the rate confirmation | yes | **reject** if over the tolerance in C6 |
| C6 | Linehaul vs rate confirmation: within $25 or 2% → pass, 2–10% → review, over 10% → reject | ≤ $25 or 2% | 2–10% **review**, >10% **reject** |
| C7 | Fuel surcharge = schedule rate × linehaul, for the pickup week | yes | **review** |
| C8 | Subtotal + accessorials + fuel = total (±$1) | yes | **review** |
| C9 | Total over **$6,000** → second look | no | **review** |

Thresholds live in one config file, so you can change them without touching code.

The 32% fuel rate in the Meridian demo is illustrative, not a confirmed carrier contract rate. It is stored as a carrier-specific schedule row for `CAR-MFC` and the applicable pickup week. C7 looks up the rate dynamically by `(carrier_id, pickup_week)`; it never falls back to a global rate. Replace demo schedule rows with verified carrier contract data before production use.

---

## 3. Recommendation rule

| If | Recommend |
|---|---|
| Every check passes | **Approve** |
| Any check says **review** (and none say reject) | **Review** |
| Any check says **reject** | **Reject** (disapprove) |

Worst result wins. The reviewer can override, but must write a reason if they do.

Auto-approval is **off**. Every invoice goes to a person, even when all checks pass.

---

## 4. Data (Supabase Postgres)

Four tables. Nothing more.

| Table | Columns |
|---|---|
| `carriers` | `carrier_id`, `name`, `ein`, `mc_number`, `usdot`, `status`, `upload_token`, `currency` (always `USD`) |
| `loads` | `load_id`, `carrier_id`, `bol_number`, `rate_confirmation_id`, `agreed_linehaul_usd`, `pickup_date`, `lane`, `status` |
| `invoices` | `id`, `carrier_id`, `file_path`, `invoice_no`, `invoice_date`, `load_id`, `bol_number`, `linehaul_usd`, `fuel_usd`, `accessorials_usd`, `total_usd`, `extracted` (JSON), `checks` (JSON), `agent_outcome`, `final_status`, `reviewer_note`, `created_at` |
| `fsc_schedules` | `carrier_id`, `pickup_week`, `rate_percent` (carrier-specific trusted input for C7) |

Carrier, load and FSC data are loaded from `seed/seed.json`. FSC rows must include `carrier_id`, `pickup_week` (the Monday of the effective week), and `rate_percent`. Updating the seed rate for a carrier/week updates that row on the next seed run; different carriers can have different rates and effective weeks. The sample Meridian rate is an explicitly illustrative demo assumption.

Connecting to the DB is one connection string (`DATABASE_URL`). Use Supabase Postgres in production and SQLite locally for testing.

---

## 5. Demo cases (the three test PDFs)

| File | Carrier | Expected | Why |
|---|---|---|---|
| `01_accept_meridian.pdf` | Meridian Freight Carriers LLC | **Approve** | Invoice MFC-2026-1184, total $3,168.00, matches rate confirmation RC-20481 |
| `02_reject_northstar.pdf` | Northstar Logistics & Transport Inc. | **Reject** | Invoice NLT-2026-0772, linehaul $4,440 is 11% over the agreed rate (agreed $4,000, implied, to confirm) |
| `03_review_blueridge.pdf` | Blue Ridge Transport Services LLC | **Review** | Invoice BRT-2026-0416, Load ID and BOL not printed, two candidate loads |

The demo PDFs print a line reading "Expected workflow outcome (test fixture)". **The app must ignore that line.** It exists only so the reviewer can compare results. Remove it before the PDFs are used as inputs, or the test becomes meaningless.

---

## 6. What to reuse from `koolkid02/invoice-checker-po`

Copy the UI. Drop the rest.

| Reuse | From | Why |
|---|---|---|
| Upload page | `web/src/pages/UploadPage.jsx` | The carrier's one screen |
| Drop zone | `web/src/components/DropZone.jsx` | Drag-and-drop PDF |
| Upload status | `web/src/components/UploadStatus.jsx` | "Received / checking / done" message |
| Upload + run endpoints | `api/index.py` (`/upload/{token}`, `/run/{doc_id}`) | Same flow, fewer routes |
| Deploy config | `vercel.json`, `requirements.txt` | Already set up for Vercel |

**Drop:** the AP workspace, ops console, PO dashboard, vendor-status page, GSTIN code, the decision/review pipeline modules, Docker files, the 28-control YAML, and the docs folder.

Check the pipeline files (`api/pipeline/*`) before copying any of them. Keep only what extracts text and runs the checks above.

---

## 7. Build order

1. Load the carrier, load and FSC seed files into Supabase.
2. Copy the upload page and endpoint. Make one PDF upload work end to end, saving to `invoices`.
3. Extract the fields from `01_accept_meridian.pdf`.
4. Write the nine checks as plain functions. Test each against the three demo PDFs.
5. Show the recommendation and the check list on one review page with Approve / Reject buttons.
6. Confirm the three outcomes match the table in section 5, then stop.

---

## 8. Out of scope

- Email intake
- Scanned PDFs (text-layer PDFs only)
- Full 48-control set (the brief's 25-control subset comes after the three demo cases pass)
- Carrier sign-in, carrier editing, resubmission workflows
- Multiple currencies or tax rules
- Payments
- Dashboards, observability and tracing
- Autonomous approval

---

## 9. Open items

1. **Agreed rate for LD-30917.** Implied as $4,000 from the 11% overcharge. Confirm against the rate confirmation in the pack.
2. **Approval limit.** $6,000 is a placeholder.
3. **FSC schedule.** Confirm the pickup-week rates the demo uses.
