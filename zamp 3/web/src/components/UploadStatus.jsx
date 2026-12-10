// One visible rendering per state and error kind. Takes only plain props: it never receives
// (and so can never show) anything from the run response (INTK-02).
const ERROR_TEXT = {
  invalid_link: "This link isn't valid or is no longer active. Please use the link you were sent, or contact accounts payable.",
  not_pdf: "That file isn't a PDF. Please choose a PDF of your invoice.",
  too_large: "That file is over 4 MB. Please send a smaller PDF.",
  server: "Something went wrong on our side. Please try again in a moment.",
  network: "We couldn't reach the server. Check your connection and try again.",
};

function CheckIcon() {
  return (
    <svg className="banner__icon" aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12 3 3 5-6" />
    </svg>
  );
}

function AlertIcon() {
  return (
    <svg className="banner__icon" aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v5" />
      <path d="M12 16.5h.01" />
    </svg>
  );
}

export default function UploadStatus({ state, fileName, reference, errorKind, onReset }) {
  let body = null;

  if (state === "uploading") {
    body = (
      <div className="banner banner--uploading">
        <div className="banner__body">Uploading {fileName}…</div>
      </div>
    );
  } else if (state === "received" || state === "processing" || state === "done") {
    body = (
      <div className="banner banner--success" role="status">
        <CheckIcon />
        <div className="banner__body">
          <div>
            <b>Received {fileName}</b> · reference <b>{reference}</b>. We're checking it now.
          </div>
          {state === "processing" && <div className="banner__muted">Checking your invoice…</div>}
          {state === "done" && (
            <div className="banner__actions">
              <button type="button" className="button button--secondary" onClick={onReset}>
                Upload another invoice
              </button>
            </div>
          )}
        </div>
      </div>
    );
  } else if (state === "error") {
    const message = ERROR_TEXT[errorKind] || ERROR_TEXT.server;
    body = (
      <div className="banner banner--danger" role="alert">
        <AlertIcon />
        <div className="banner__body">
          <div>{message}</div>
          {errorKind !== "invalid_link" && (
            <div className="banner__actions">
              <button type="button" className="button button--danger" onClick={onReset}>
                Try again
              </button>
            </div>
          )}
        </div>
      </div>
    );
  }

  return <div aria-live="polite">{body}</div>;
}
