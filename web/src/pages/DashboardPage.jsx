import { useState } from "react";
import { Link } from "react-router-dom";
import { listInvoices } from "../api.js";
import { FINAL_WORDS, OUTCOME_WORDS, formatDateTime, formatUsd } from "../labels.js";
import useRunFeed from "../ops/useRunFeed.js";
import AppNavigation from "../components/AppNavigation.jsx";
// Reviewer dashboard /dashboard: every run, newest first. Refreshes every 3 seconds while any row is still running.
const REFRESH_MS = 3000;

function recommendationText(row) {
  if (row.agent_outcome) return OUTCOME_WORDS[row.agent_outcome] || row.agent_outcome;
  return row.run_state === "received" ? "Waiting to start" : "Checking now";
}

function decisionText(row) {
  if (!row.agent_outcome) return "–";
  return FINAL_WORDS[row.final_status] || row.final_status;
}

export default function DashboardPage() {
  const [version, setVersion] = useState(0);
  const feed = useRunFeed({
    key: `dashboard:${version}`,
    load: listInvoices,
    intervalMs: REFRESH_MS,
    shouldStop: (rows) => rows.every((row) => row.run_state === "finished"),
  });
  const rows = Array.isArray(feed.data) ? feed.data : null;

  const counts = { approve: 0, review: 0, reject: 0, waiting: 0 };
  for (const row of rows || []) {
    if (row.agent_outcome && counts[row.agent_outcome] !== undefined) counts[row.agent_outcome] += 1;
    if (row.agent_outcome && (row.final_status === "pending" || row.final_status === "needs_info")) {
      counts.waiting += 1;
    }
  }

  return (
    <div className="page">
      <AppNavigation/>
      
      <main className="column column--wide">
        <div className="dash-head">
          <h1>Invoice checks</h1>
          <button type="button" className="button button--secondary" onClick={() => setVersion((v) => v + 1)}>
            Refresh
          </button>
        </div>

        {feed.error && rows !== null && (
          <p className="vendor-muted">Could not refresh just now. Showing the last list we had.</p>
        )}

        <div className="dash-kpis">
          <div className="dash-kpi">
            <div className="dash-kpi__label">{OUTCOME_WORDS.approve}</div>
            <div className="dash-kpi__value">{counts.approve}</div>
          </div>
          <div className="dash-kpi">
            <div className="dash-kpi__label">{OUTCOME_WORDS.review}</div>
            <div className="dash-kpi__value">{counts.review}</div>
          </div>
          <div className="dash-kpi">
            <div className="dash-kpi__label">{OUTCOME_WORDS.reject}</div>
            <div className="dash-kpi__value">{counts.reject}</div>
          </div>
          <div className="dash-kpi">
            <div className="dash-kpi__label">{FINAL_WORDS.pending}</div>
            <div className="dash-kpi__value">{counts.waiting}</div>
          </div>
        </div>

        {rows !== null && rows.length === 0 && (
          <p className="vendor-empty">No invoices yet. Upload one from a carrier link to see it here.</p>
        )}

        {rows !== null && rows.length > 0 && (
          <div className="dash-table-wrap">
            <table className="dash-table">
              <thead>
                <tr>
                  <th>Received</th>
                  <th>Carrier</th>
                  <th>Invoice no.</th>
                  <th className="dash-num">Total</th>
                  <th>Recommendation</th>
                  <th>Decision</th>
                  <th>Why</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <td>{formatDateTime(row.created_at)}</td>
                    <td>{row.carrier_name}</td>
                    <td>{row.invoice_no || <span className="dash-muted">Not read</span>}</td>
                    <td className="dash-num">{formatUsd(row.total_usd)}</td>
                    <td>{recommendationText(row)}</td>
                    <td>{decisionText(row)}</td>
                    <td>{row.headline}</td>
                    <td>
                      <Link to={`/review/${encodeURIComponent(row.id)}`}>Open</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
