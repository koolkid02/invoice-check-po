// Carrier-facing progress for one invoice. Plain words only: no check IDs and no internal outcomes.
// Input is one status view from the API: {stages, finished, final_status, ...}.

export const STEP_ORDER = ["received", "reading", "checking", "waiting"];

export const STEP_LABELS = {
  received: "Received",
  reading: "Reading invoice",
  checking: "Checking against load and rate",
  waiting: "Waiting for review",
  needs_info: "Needs more info",
  approved: "Approved",
  rejected: "Rejected",
};

export const STEP_SENTENCES = {
  received: "We have your invoice.",
  reading: "We are reading the PDF.",
  checking: "We are checking it against the load and the agreed rate.",
  waiting: "A person is reviewing your invoice.",
  needs_info: "We need a few more details from you. The message is below.",
  approved: "Your invoice has been approved.",
  rejected: "Your invoice was rejected. Please contact accounts payable with any questions.",
};

// Which step the invoice is at right now.
export function currentStep(view) {
  if (view.final_status === "approved") return "approved";
  if (view.final_status === "rejected") return "rejected";
  if (view.final_status === "needs_info" && view.info_request) return "needs_info";
  if (view.finished) return "waiting";
  const extract = (view.stages || []).find((s) => s.stage === "extract");
  if (!extract || extract.status === "pending" || extract.status === "running") return "reading";
  return "checking";
}

// The tracker rows: each step is done, the current one, or still to come.
// A decided invoice shows every review step as done and ends on Approved or Rejected.
export function trackerSteps(view) {
  const now = currentStep(view);
  if (now === "approved" || now === "rejected" || now === "needs_info") {
    return [
      ...STEP_ORDER.map((key) => ({ key, label: STEP_LABELS[key], state: "done" })),
      { key: now, label: STEP_LABELS[now], state: "final" },
    ];
  }
  const index = STEP_ORDER.indexOf(now);
  return STEP_ORDER.map((key, i) => ({
    key,
    label: STEP_LABELS[key],
    state: i < index ? "done" : i === index ? "current" : "todo",
  }));
}
