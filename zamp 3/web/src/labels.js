// Friendly words and formatters shared by every page. Keep the wording the same on each screen.
// Money is USD only.

export const STATUS_WORDS = {
  pending: "Waiting",
  running: "Checking",
  done: "Done",
  skipped: "Not needed",
  failed: "Could not read",
};

export const RESULT_WORDS = {
  pass: "Passed",
  review: "Needs a closer look",
  reject: "Problem found",
  approve: "Looks good",
  skip: "Not needed",
};

export const OUTCOME_WORDS = {
  approve: "Looks good",
  review: "Needs a closer look",
  reject: "Problems found",
};

export const FINAL_WORDS = {
  pending: "Waiting for a decision",
  approved: "Approved",
  rejected: "Rejected",
  needs_info: "Needs more info",
};

const DASH = "–";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const two = (n) => String(n).padStart(2, "0");

// "$6,140.00". A dash when there is no number.
export function formatUsd(value) {
  if (value === null || value === undefined || value === "") return DASH;
  const n = Number(value);
  return Number.isFinite(n) ? usd.format(n) : DASH;
}

// "2 Dec 2026". A plain YYYY-MM-DD is read as a calendar day (no time zone shift).
// Any other ISO timestamp is shown in the viewer's local time.
export function formatDate(value) {
  if (!value) return DASH;
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value));
  if (day) return `${Number(day[3])} ${MONTHS[Number(day[2]) - 1]} ${day[1]}`;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return DASH;
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

// "2 Dec 2026, 14:05" in the viewer's local time, 24-hour clock.
export function formatDateTime(value) {
  if (!value) return DASH;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return DASH;
  return `${formatDate(value)}, ${two(d.getHours())}:${two(d.getMinutes())}`;
}
