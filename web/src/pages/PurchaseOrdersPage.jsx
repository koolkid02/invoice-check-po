
import { useEffect, useState } from "react";
import {
  getPurchaseOrders,
  createPurchaseOrder,
} from "../api.js";
import { formatUsd } from "../labels.js";
import AppNavigation from "../components/AppNavigation.jsx";

const EMPTY_FORM = {
  load_id: "",
  carrier_id: "",
  bol_number: "",
  rate_confirmation_id: "",
  agreed_linehaul_usd: "",
  fuel_surcharge_applicable: true,
  pickup_date: "",
  lane: "",
};

export default function PurchaseOrdersPage() {
  const [orders, setOrders] = useState([]);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [formData, setFormData] = useState(EMPTY_FORM);

  async function loadOrders() {
    setLoading(true);

    const result = await getPurchaseOrders();

    if (result.ok && Array.isArray(result.data)) {
      setOrders(result.data);
      setError("");
    } else {
      setError("Could not load purchase orders.");
    }

    setLoading(false);
  }

  async function handleSaveOrder(event) {
    event.preventDefault();
    setSaving(true);
    setFormError("");

    const result = await createPurchaseOrder({
      ...formData,
      agreed_linehaul_usd: Number(formData.agreed_linehaul_usd),
    });

    if (!result.ok) {
      setFormError(
        result.data?.detail || "Could not save purchase order."
      );
      setSaving(false);
      return;
    }

    setFormData(EMPTY_FORM);
    setShowForm(false);

    await loadOrders();
    setSaving(false);
  }

  function updateField(field, value) {
    setFormData((previous) => ({
      ...previous,
      [field]: value,
    }));
  }

  useEffect(() => {
    loadOrders();
  }, []);

  const filtered = orders.filter((order) => {
    const query = search.toLowerCase();

    return [
      order.load_id,
      order.carrier_id,
      order.bol_number,
      order.rate_confirmation_id,
      order.lane,
    ].some((value) =>
      String(value || "").toLowerCase().includes(query)
    );
  });

  return (
    <div className="page">
      <AppNavigation />

      <main className="column column--wide">
        {/* Page header */}
        <div className="dash-head">
          <div>
            <h1>Purchase Orders</h1>
            <p className="vendor-muted">
              Commercial reference records used for invoice verification.
            </p>
          </div>

          <div className="row">
            <button
              type="button"
              className="button button--secondary"
              onClick={loadOrders}
            >
              Refresh
            </button>

            <button
              type="button"
              className="button"
              onClick={() => {
                setShowForm(!showForm);
                setFormError("");
              }}
            >
              {showForm ? "Cancel" : "+ Add New Order"}
            </button>
          </div>
        </div>

        {/* Add new order form */}
        {showForm && (
          <form className="order-form" onSubmit={handleSaveOrder}>
            <h2>Add New Order</h2>

            <div className="order-form__grid">
              <label>
                PO / Load ID
                <input
                  required
                  value={formData.load_id}
                  onChange={(e) => updateField("load_id", e.target.value)}
                />
              </label>

              <label>
                Carrier ID
                <input
                  required
                  value={formData.carrier_id}
                  onChange={(e) => updateField("carrier_id", e.target.value)}
                />
              </label>

              <label>
                BOL
                <input
                  required
                  value={formData.bol_number}
                  onChange={(e) => updateField("bol_number", e.target.value)}
                />
              </label>

              <label>
                Rate confirmation
                <input
                  required
                  value={formData.rate_confirmation_id}
                  onChange={(e) =>
                    updateField("rate_confirmation_id", e.target.value)
                  }
                />
              </label>

              <label>
                Agreed linehaul (USD)
                <input
                  required
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={formData.agreed_linehaul_usd}
                  onChange={(e) =>
                    updateField("agreed_linehaul_usd", e.target.value)
                  }
                />
              </label>

              <label>
                FSC
                <select
                  value={String(formData.fuel_surcharge_applicable)}
                  onChange={(e) =>
                    updateField(
                      "fuel_surcharge_applicable",
                      e.target.value === "true"
                    )
                  }
                >
                  <option value="true">Applicable</option>
                  <option value="false">Not applicable</option>
                </select>
              </label>

              <label>
                Pickup date
                <input
                  required
                  type="date"
                  value={formData.pickup_date}
                  onChange={(e) => updateField("pickup_date", e.target.value)}
                />
              </label>

              <label>
                Lane
                <input
                  required
                  placeholder="e.g. Atlanta, GA to Nashville, TN"
                  value={formData.lane}
                  onChange={(e) => updateField("lane", e.target.value)}
                />
              </label>
            </div>

            {formError && (
              <p className="form-error">{formError}</p>
            )}

            <button
              type="submit"
              className="button"
              disabled={saving}
            >
              {saving ? "Saving..." : "Save Order"}
            </button>
          </form>
        )}

        {/* Summary cards */}
        <div className="dash-kpis">
          <div className="dash-kpi">
            <div className="dash-kpi__label">Total purchase orders</div>
            <div className="dash-kpi__value">{orders.length}</div>
          </div>

          <div className="dash-kpi">
            <div className="dash-kpi__label">Active</div>
            <div className="dash-kpi__value">
              {orders.filter((order) => order.status === "active").length}
            </div>
          </div>
        </div>

        {/* Search */}
        <input
          type="search"
          className="field"
          placeholder="Search by PO, carrier, BOL or lane..."
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />

        {loading && (
          <p className="vendor-muted">Loading purchase orders...</p>
        )}

        {error && <p className="vendor-muted">{error}</p>}

        {!loading && !error && filtered.length === 0 && (
          <p className="vendor-empty">
            No matching purchase orders found.
          </p>
        )}

        {/* Purchase orders table */}
        {!loading && !error && filtered.length > 0 && (
          <div className="dash-table-wrap">
            <table className="dash-table">
              <thead>
                <tr>
                  <th>PO / Load ID</th>
                  <th>Carrier</th>
                  <th>BOL</th>
                  <th>Rate confirmation</th>
                  <th className="dash-num">Agreed linehaul</th>
                  <th>FSC</th>
                  <th>Pickup date</th>
                  <th>Lane</th>
                  <th>Status</th>
                </tr>
              </thead>

              <tbody>
                {filtered.map((order) => (
                  <tr key={order.load_id}>
                    <td>{order.load_id}</td>
                    <td>{order.carrier_id}</td>
                    <td>{order.bol_number || "–"}</td>
                    <td>{order.rate_confirmation_id || "–"}</td>
                    <td className="dash-num">
                      {formatUsd(order.agreed_linehaul_usd)}
                    </td>
                    <td>
                      {order.fuel_surcharge_applicable
                        ? order.fsc_basis || "Applicable"
                        : "Not applicable"}
                    </td>
                    <td>{order.pickup_date || "–"}</td>
                    <td>{order.lane || "–"}</td>
                    <td>{order.status || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <p className="vendor-muted">
          Purchase orders are loaded directly from the SQLite database.
        </p>
      </main>
    </div>
  );
}
