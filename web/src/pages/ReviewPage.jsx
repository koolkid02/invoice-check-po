import { Fragment, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { decideInvoice, errorText, getInvoice, pdfUrl, sendInfoRequest } from "../api.js";
import PdfViewer from "../ap/PdfViewer.jsx";
import RunTimeline from "../components/RunTimeline.jsx";
import useRunFeed from "../ops/useRunFeed.js";
import { FINAL_WORDS, OUTCOME_WORDS, RESULT_WORDS, formatDate, formatDateTime, formatUsd } from "../labels.js";

// Reviewer screen /review/:id: the PDF, the extracted fields, the checks, the recommendation, the steps,
// and the decision. Approving or rejecting here records a decision only. Nothing is paid from this screen.
const REASON_MAX = 500;
const MESSAGE_MAX = 1000;
const POLL_MS = 1500;
const CHECK_TONE = { pass: "ok", review: "warn", reject: "bad", skip: "muted" };
const CONFIRM_WORDS = { approve: "Confirm approval", reject: "Confirm rejection" };
const LEGEND =
  "Looks good means every check passed. Needs a closer look means a person must confirm something. " +
  "Problems found means a check failed.";

function stageLabel(stages, stageId) {
  const found = stages.find((s) => s.stage === stageId);
  return found ? found.label : "Check";
}

export default function ReviewPage() {
  const { id } = useParams();
  const [version, setVersion] = useState(0);
  const [override, setOverride] = useState(null); // "approve" | "reject" when the chosen decision differs from the recommendation
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState(null);
  const [messageText, setMessageText] = useState(null); // null shows the drafted message until the reviewer edits it
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState(null);

  const feed = useRunFeed({
    key: `${id}:${version}`,
    load: () => getInvoice(id),
    intervalMs: POLL_MS,
    shouldStop: (data) => data.finished,
  });
  const inv = feed.data && feed.data.id === id ? feed.data : null;

  if (feed.notFound) {
    return (
      <div className="page">
        <main className="column">
          <Link to="/dashboard" className="review-back">
            Back to all invoices
          </Link>
          <p className="vendor-empty">We could not find that invoice.</p>
        </main>
      </div>
    );
  }

  if (!inv) {
    return (
      <div className="page">
        <main className="column">
          <Link to="/dashboard" className="review-back">
            Back to all invoices
          </Link>
          <p className="vendor-muted">{feed.error ? "Could not load this invoice. Try again in a moment." : "Loading the invoice…"}</p>
        </main>
      </div>
    );
  }

  const stages = inv.stages || [];
  const outcome = inv.agent_outcome;
  const finished = inv.finished;
  const decided = inv.final_status === "approved" || inv.final_status === "rejected";
  const needsInfo = inv.final_status === "needs_info";
  const shownMessage = messageText !== null ? messageText : inv.info_request_draft || "";
  const failedRules = Array.isArray(inv.failed_rules) ? inv.failed_rules : [];
  const showRules = (outcome === "reject" || inv.final_status === "rejected") && failedRules.length > 0;
  const extracted = inv.extracted || null;
  const recommend = stages.find((s) => s.stage === "recommend");
  const checks = Array.isArray(inv.checks) ? inv.checks : [];
  // A decision differs from the recommendation when it is not the recommended word (approve for approve, reject for reject).
  const isOverride = (decision) => finished && decision !== outcome;

  const fields = [
    [extracted && extracted.carrier_name ? "Carrier" : "Carrier (from the link)", extracted && extracted.carrier_name ? extracted.carrier_name : inv.carrier_name],
    ["Invoice number", inv.invoice_no || "Not read"],
    ["Invoice date", inv.invoice_date ? formatDate(inv.invoice_date) : "Not read"],
    ["Load ID", (extracted && extracted.load_id) || "Not printed"],
    ["Matched load", (extracted && extracted.matched_load_id) || "No single load matched"],
    ["BOL", (extracted && extracted.bol_number) || "Not printed"],
    ["Linehaul", formatUsd(inv.linehaul_usd)],
    ["Fuel surcharge", formatUsd(inv.fuel_usd)],
    ["Accessorials", formatUsd(inv.accessorials_usd)],
    ["Total", formatUsd(inv.total_usd)],
  ];
  if (extracted && extracted.lane) fields.push(["Lane", extracted.lane]);
  if (extracted && extracted.service_date) fields.push(["Service date", formatDate(extracted.service_date)]);

  async function submit(decision, text) {
    setBusy(true);
    setServerError(null);
    const result = await decideInvoice(id, decision, text);
    setBusy(false);
    if (result.ok) {
      setOverride(null);
      setReason("");
      setVersion((v) => v + 1);
      return;
    }
    setServerError(errorText(result, "The decision could not be saved. Please try again."));
    if (result.status === 409) setVersion((v) => v + 1);
  }

  function choose(decision) {
    if (busy) return;

    if (decision === "needs_info") {
      setOverride(null);
      setReason("");
      setServerError(null);
      submit("needs_info", null);
      return;
    }

    if (isOverride(decision)) {
      setOverride(decision);
      setReason("");
      setServerError(null);
      return;
    }

    submit(decision, null);
  }

  async function sendMessage() {
    const text = shownMessage.trim();
    if (!text || sending) return;
    setSending(true);
    setSendError(null);
    const result = await sendInfoRequest(id, text);
    setSending(false);
    if (result.ok) {
      setMessageText(null);
      setVersion((v) => v + 1);
      return;
    }
    setSendError(errorText(result, "The message could not be sent. Please try again."));
    if (result.status === 409) setVersion((v) => v + 1);
  }

  function cancelOverride() {
    setOverride(null);
    setReason("");
  }

  return (
    <div className="page">
      <main className="column column--wide">
        <div className="review-head">
          <Link to="/dashboard" className="review-back">
            Back to all invoices
          </Link>
          <h1>
            {inv.invoice_no || "Invoice not read"} · {inv.carrier_name}
          </h1>
          <p className="review-meta">
            {inv.reference} · {inv.file_name || "no file name"}
          </p>
        </div>

        <div className="review-body">
          <section className="review-pdf" aria-label="The PDF">
            <h2 className="review-card__title">The PDF</h2>
            {inv.has_pdf && (
              <p>
                <a className="review-linkbutton" href={pdfUrl(id)} target="_blank" rel="noopener noreferrer">
                  Open the PDF in a new tab
                </a>
              </p>
            )}
            <PdfViewer url={inv.has_pdf ? pdfUrl(id) : null} />
          </section>

          <div className="review-side">
            {finished && (
              <section className="review-card" aria-label="Recommendation">
                <h2 className="review-card__title">Recommendation</h2>
                <p className="review-recommend">{OUTCOME_WORDS[outcome] || outcome}</p>
                <p className="review-explain">{recommend ? recommend.detail : ""}</p>
                <p className="review-explain">{LEGEND}</p>
              </section>
            )}

            {showRules && (
              <section className="rules-panel" aria-label="Not compliant with our rules">
                <h2 className="rules-panel__title">Not compliant with our rules</h2>
                <ul className="rules-panel__list">
                  {failedRules.map((rule) => (
                    <li key={rule}>{rule}</li>
                  ))}
                </ul>
              </section>
            )}

            {needsInfo && (
              <section className="review-card" aria-label="Message to the carrier">
                <h2 className="review-card__title">Request additional information</h2>
                {inv.info_request_sent_at ? (
                  <div className="carrier-message">
                    <p className="carrier-message__text">{inv.info_request_message}</p>
                    <p className="carrier-message__time">Sent {formatDateTime(inv.info_request_sent_at)}</p>
                  </div>
                ) : (
                  <>
                    {sendError && (
                      <div className="banner banner--danger" role="alert">
                        <div className="banner__body">{sendError}</div>
                      </div>
                    )}
                    <div className="review-field">
                      <label htmlFor="carrier-message" className="review-field__label">
                        M What information or documents do you need from the vendor?
                      </label>
                      <textarea
                        id="carrier-message"
                        className="review-textarea"
                        rows={6}
                        maxLength={MESSAGE_MAX}
                        value={shownMessage}
                        onChange={(e) => setMessageText(e.target.value)}
                      />
                      <div className="review-field__help">
                        Edit the drafted message if needed. The carrier sees it only after you send it.{" "}
                        {shownMessage.length} of {MESSAGE_MAX} characters.
                      </div>
                    </div>
                    <div className="review-actions">
                      <button
                        type="button"
                        className="review-btn review-btn--approve"
                        disabled={sending || !shownMessage.trim()}
                        onClick={sendMessage}
                      >
                        Record Request
                      </button>
                    </div>
                  </>
                )}
              </section>
            )}

            <section className="review-card" aria-label="Extracted fields">
              <h2 className="review-card__title">Extracted fields</h2>
              <dl className="fields-list">
                {fields.map(([label, value]) => (
                  <Fragment key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                  </Fragment>
                ))}
              </dl>
            </section>

            <section className="review-card" aria-label="Checks">
              <h2 className="review-card__title">Checks</h2>
              {checks.length === 0 ? (
                <p className="review-empty">No checks ran. The PDF could not be read.</p>
              ) : (
                <ul className="review-checks">
                  {checks.map((c) => (
                    <li key={c.id} className="review-check">
                      <span className={`review-chip review-chip--${CHECK_TONE[c.result] || "muted"} review-check__pill`}>
                        {RESULT_WORDS[c.result] || c.result}
                      </span>
                      <div className="review-check__body">
                        <div>{stageLabel(stages, c.id)}</div>
                        <div className="review-check__msg">{c.detail}</div>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="review-card" aria-label="Steps">
              <h2 className="review-card__title">Steps</h2>
              <RunTimeline stages={stages} finished={finished} agentOutcome={outcome} showBanner={false} />
            </section>

            <section className="review-card review-decision" aria-label="Your decision">
              <h2 className="review-card__title">Your decision</h2>

              {decided && (
                <>
                  <p className="review-recommend">{FINAL_WORDS[inv.final_status] || inv.final_status}</p>
                  {inv.reviewer_note && <p className="review-explain">Reason: {inv.reviewer_note}</p>}
                </>
              )}

              {!decided && !finished && (
                <p className="review-explain">The checks are still running. You can decide when they finish.</p>
              )}

          {!decided && finished && (
            <>
              {serverError && (
                <div className="banner banner--danger" role="alert">
                  <div className="banner__body">{serverError}</div>
                </div>
              )}

              <div className="review-actions">
                <button
                  type="button"
                  className="review-btn review-btn--approve"
                  disabled={busy}
                  onClick={() => choose("approve")}
                >
                  Approve
                </button>

                <button
                  type="button"
                  className="review-btn review-btn--reject"
                  disabled={busy}
                  onClick={() => choose("reject")}
                >
                  Reject
                </button>

                <button
                  type="button"
                  className="review-btn"
                  disabled={busy || needsInfo}
                  onClick={() => choose("needs_info")}
                >
                  Request More Information
                </button>
              </div>

              <p className="review-field__help">
                Approving here records your decision. It does not pay anyone.
              </p>

              {override && (
                <div className="review-field">
                  <label htmlFor="override-reason" className="review-field__label">
                    Why are you overriding the recommendation?
                  </label>

                  <textarea
                    id="override-reason"
                    className="review-textarea"
                    rows={3}
                    maxLength={REASON_MAX}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />

                  <div className="review-field__help">
                    Required. The recommendation is "{OUTCOME_WORDS[outcome] || outcome}". {reason.length} of {REASON_MAX} characters.
                  </div>

                  <div className="review-actions">
                    <button
                      type="button"
                      className={`review-btn review-btn--${override}`}
                      disabled={busy || !reason.trim()}
                      onClick={() => submit(override, reason.trim())}
                    >
                      {CONFIRM_WORDS[override]}
                    </button>

                    <button
                      type="button"
                      className="review-btn"
                      disabled={busy}
                      onClick={cancelOverride}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </>
          )}


              
            </section>
          </div>
        </div>
      </main>
    </div>
  );
}
