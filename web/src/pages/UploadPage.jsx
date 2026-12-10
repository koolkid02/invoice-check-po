import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { getCarrierInvoices, getUploadStatus, runInvoice, uploadInvoice } from "../api.js";
import VendorHeader from "../components/VendorHeader.jsx";
import DropZone from "../components/DropZone.jsx";
import UploadStatus from "../components/UploadStatus.jsx";
import RecentInvoices from "../components/RecentInvoices.jsx";
import RunTimeline from "../components/RunTimeline.jsx";
import useRunFeed from "../ops/useRunFeed.js";

export const MAX_BYTES = 4 * 1024 * 1024; // same cap as the server
const RUN_POLL_MS = 500;
const LIST_RETRY_MS = 5000;

function uploadErrorKind(status) {
  if (status === 0) return "network";
  if (status === 404) return "invalid_link";
  if (status === 400 || status === 415) return "not_pdf";
  if (status === 413) return "too_large";
  return "server";
}

// The carrier upload page /u/:token. It uploads one PDF, then polls the run_log until the checks finish
// and shows each step as it happens. Carriers see their own check results here (confirmed by the user).
export default function UploadPage() {
  const { token } = useParams();
  const [state, setState] = useState("idle"); // idle | uploading | received | processing | error (done is derived)
  const [errorKind, setErrorKind] = useState(null);
  const [fileName, setFileName] = useState("");
  const [reference, setReference] = useState("");
  const [docId, setDocId] = useState(null);
  const [listVersion, setListVersion] = useState(0);

  // The carrier's invoice list: loaded once per change. It also tells us whether the link is valid.
  const listFeed = useRunFeed({
    key: `${token}:${listVersion}`,
    load: () => getCarrierInvoices(token),
    intervalMs: LIST_RETRY_MS,
    shouldStop: () => true,
  });

  // The live run view for the invoice just uploaded.
  const runFeed = useRunFeed({
    key: docId,
    load: () => getUploadStatus(token, docId),
    intervalMs: RUN_POLL_MS,
    shouldStop: (data) => data.finished,
  });

  const runData = runFeed.data && docId && runFeed.data.doc_id === docId ? runFeed.data : null;
  const finished = !!(runData && runData.finished);
  const linkBroken = listFeed.notFound || runFeed.notFound || errorKind === "invalid_link";

  // When a run finishes, the carrier's list is loaded again so the new invoice shows up there.
  useEffect(() => {
    if (finished) setListVersion((v) => v + 1);
  }, [finished]);

  let shownState = state;
  if (state === "processing" && finished) shownState = "done";
  const busy = shownState === "uploading" || shownState === "received" || shownState === "processing";

  function fail(kind) {
    setErrorKind(kind);
    setState("error");
  }

  function reset() {
    if (linkBroken) return;
    setState("idle");
    setErrorKind(null);
    setDocId(null);
    setReference("");
    setFileName("");
  }

  async function onFile(file) {
    setFileName(file.name);
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) return fail("not_pdf");
    if (file.size > MAX_BYTES) return fail("too_large");
    setErrorKind(null);
    setState("uploading");
    const up = await uploadInvoice(token, file);
    if (!up.ok) return fail(uploadErrorKind(up.status));
    setReference(up.data.reference);
    setDocId(up.data.doc_id);
    setState("received");
    const started = await runInvoice(up.data.doc_id);
    // Any HTTP 2xx means the run has started. The live view shows what happens next.
    if (!started.ok) return fail(started.status === 0 ? "network" : "server");
    setState("processing");
  }

  return (
    <div className="page">
      <VendorHeader />
      <main className="column">
        <div>
          <h1>Send us your invoice</h1>
          <p className="intro">
            Drop the PDF here. We will read it, run our checks, and show you each step below.
          </p>
        </div>
        <DropZone onFile={onFile} disabled={busy || linkBroken} />
        <UploadStatus
          state={linkBroken ? "error" : shownState}
          fileName={fileName}
          reference={reference}
          errorKind={linkBroken ? "invalid_link" : errorKind}
          onReset={reset}
        />
        {docId && (
          <section className="run-section" aria-label="Progress for this invoice">
            <h2 className="vendor-section__title">What we are doing with this invoice</h2>
            <RunTimeline
              stages={runData ? runData.stages : []}
              finished={finished}
              agentOutcome={runData ? runData.agent_outcome : null}
            />
            {runFeed.error && <p className="vendor-muted">Could not refresh just now. We will keep trying.</p>}
          </section>
        )}
        {!linkBroken && listFeed.data && <RecentInvoices items={listFeed.data} />}
        <p className="link-note">
          <Link to={`/u/${encodeURIComponent(token)}/status`}>Track all your invoices</Link>
        </p>
        {!linkBroken && (
          <p className="vendor-note">This link is personal to your company. Please do not forward it.</p>
        )}
      </main>
    </div>
  );
}
