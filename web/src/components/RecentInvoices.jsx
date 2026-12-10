import { STEP_LABELS, currentStep } from "../progress.js";

// "Your invoices": friendly fields only (reference, file name, where it is now). No check IDs and no amounts.
const PILL_CLASS = {
  received: "vendor-pill vendor-pill--received",
  reading: "vendor-pill vendor-pill--received",
  checking: "vendor-pill vendor-pill--received",
  waiting: "vendor-pill vendor-pill--review",
  needs_info: "vendor-pill vendor-pill--review",
  approved: "vendor-pill vendor-pill--approved",
  rejected: "vendor-pill vendor-pill--rejected",
};

export default function RecentInvoices({ items }) {
  return (
    <section className="vendor-section">
      <h2 className="vendor-section__title">Your invoices</h2>
      {items.length === 0 ? (
        <p className="vendor-empty">No invoices yet.</p>
      ) : (
        <div className="vendor-table-wrap">
          <table className="vendor-table">
            <thead>
              <tr>
                <th>Reference</th>
                <th>File</th>
                <th>Where it is now</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => {
                const step = currentStep(item);
                return (
                  <tr key={item.doc_id}>
                    <td>{item.reference}</td>
                    <td>{item.file_name || <span className="vendor-muted">Unnamed file</span>}</td>
                    <td>
                      <span className={PILL_CLASS[step]}>{STEP_LABELS[step]}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
