import { Link, useParams } from "react-router-dom";
import { getCarrierInvoices } from "../api.js";
import VendorHeader from "../components/VendorHeader.jsx";
import useRunFeed from "../ops/useRunFeed.js";
import { formatDateTime } from "../labels.js";
import { STEP_SENTENCES, currentStep, trackerSteps } from "../progress.js";

const STATUS_REFRESH_MS = 4000;

const INVALID_LINK_TEXT =
  "This link isn't valid or is no longer active. Please use the link you were sent, or contact accounts payable.";

// One invoice: its reference, file name, a sentence about where it is, and the step tracker.
function InvoiceTracker({ view }) {
  const now = currentStep(view);
  const steps = trackerSteps(view);
  return (
    <section className="invoice-card" aria-label={`Progress for ${view.reference}`}>
      <div className="invoice-card__head">
        <div className="invoice-card__ref">{view.reference}</div>
        {view.file_name && <div className="invoice-card__file">{view.file_name}</div>}
      </div>
      <p className="status-sentence">{STEP_SENTENCES[now]}</p>
      <ol className="tracker">
        {steps.map((step) => (
          <li
            key={step.key}
            className={`tracker__step tracker__step--${step.state}${step.key === "rejected" ? " tracker__step--rejected" : ""}`}
          >
            <span className="tracker__dot" aria-hidden="true" />
            <span>{step.label}</span>
          </li>
        ))}
      </ol>

      {view.final_status === "needs_info" && view.info_request && (
        <div className="carrier-message" aria-label="Message from us">
          <h2 className="carrier-message__title">Message from us</h2>
          <p className="carrier-message__text">{view.info_request.message}</p>
          <p className="carrier-message__time">Sent {formatDateTime(view.info_request.sent_at)}</p>
        </div>
      )}

      {view.final_status === "rejected" && view.failed_rules && view.failed_rules.length > 0 && (
        <div className="rules-panel" aria-label="Not compliant with our rules">
          <h2 className="rules-panel__title">Not compliant with our rules</h2>
          <ul className="rules-panel__list">
            {view.failed_rules.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

// The carrier status page /u/:token/status. The token identifies the carrier; an unknown token is refused.
// Friendly wording only, with no check IDs and no internal outcomes.
export default function CarrierStatusPage() {
  const { token } = useParams();
  const feed = useRunFeed({
    key: token,
    load: () => getCarrierInvoices(token),
    intervalMs: STATUS_REFRESH_MS,
    shouldStop: () => false,
  });
  const invoices = Array.isArray(feed.data) ? feed.data : null;

  return (
    <div className="page">
      <VendorHeader />
      <main className="column">
        <div>
          <h1>Your invoices</h1>
          <p className="intro">Here is where each of your invoices is. This page updates on its own.</p>
        </div>

        {feed.notFound && (
          <div className="banner banner--danger" role="alert">
            <div className="banner__body">{INVALID_LINK_TEXT}</div>
          </div>
        )}

        {!feed.notFound && invoices === null && <p className="vendor-muted">Loading your invoices…</p>}

        {!feed.notFound && invoices !== null && invoices.length === 0 && (
          <p className="vendor-empty">
            No invoices yet. <Link to={`/u/${encodeURIComponent(token)}`}>Send one from the upload page</Link>.
          </p>
        )}

        {!feed.notFound && invoices !== null && invoices.map((view) => <InvoiceTracker key={view.doc_id} view={view} />)}

        {!feed.notFound && feed.error && (
          <p className="vendor-muted">Could not refresh just now. The list below may be a little behind.</p>
        )}

        {!feed.notFound && (
          <p className="link-note">
            <Link to={`/u/${encodeURIComponent(token)}`}>Back to the upload page</Link>
          </p>
        )}
        {!feed.notFound && (
          <p className="vendor-note">This link is personal to your company. Please do not forward it.</p>
        )}
      </main>
    </div>
  );
}
