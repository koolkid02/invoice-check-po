import { OUTCOME_WORDS, RESULT_WORDS, STATUS_WORDS } from "../labels.js";

// The live run view: one row per step (read the PDF, each check, the recommendation).
// Read-only: it only draws the stages it is given, so the upload page and the review page share it.
// Stages come from the API as {seq, stage, label, status, result, detail}. The internal stage key is never shown.

const BANNER_CLASS = {
  approve: "banner--success",
  review: "banner--uploading",
  reject: "banner--danger",
};

const PLAIN_STAGES = new Set(["ingest", "extract"]);

function toneFor(stage) {
  if (stage.status === "running") return "running";
  if (stage.status === "failed") return "bad";
  if (stage.status === "done") {
    if (stage.result === "reject") return "bad";
    if (stage.result === "review") return "warn";
    return "done";
  }
  return "pending";
}

function wordFor(stage) {
  if (stage.status === "done") {
    if (stage.stage === "recommend") return OUTCOME_WORDS[stage.result] || STATUS_WORDS.done;
    if (PLAIN_STAGES.has(stage.stage)) return STATUS_WORDS.done;
    return RESULT_WORDS[stage.result] || STATUS_WORDS.done;
  }
  return STATUS_WORDS[stage.status] || "";
}

export default function RunTimeline({ stages = [], finished = false, agentOutcome = null, showBanner = true }) {
  return (
    <section className="run-timeline" aria-label="Progress">
      {stages.length === 0 ? (
        <p className="vendor-muted">Waiting for the first step.</p>
      ) : (
        <ol className="ops-stages">
          {stages.map((stage) => (
            <li key={stage.seq} className={`ops-stage ops-stage--${toneFor(stage)}`}>
              <div className="ops-stage__state">{wordFor(stage)}</div>
              <div className="ops-stage__name">{stage.label}</div>
              {stage.detail && <div className="ops-stage__summary">{stage.detail}</div>}
            </li>
          ))}
        </ol>
      )}
      {showBanner && finished && agentOutcome && (
        <div className={`banner ${BANNER_CLASS[agentOutcome] || "banner--uploading"}`} role="status">
          <div className="banner__body">
            <div>
              <b>{OUTCOME_WORDS[agentOutcome] || agentOutcome}</b>
            </div>
            <div className="banner__muted">A person makes the final decision.</div>
          </div>
        </div>
      )}
    </section>
  );
}
