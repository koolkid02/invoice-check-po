// Thin fetch helpers. Each returns {ok, status, data} and never throws:
// an HTTP error keeps its status, a network failure becomes status 0. Only relative /api paths are used.
async function call(url, options) {
  try {
    const res = await fetch(url, options);
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    return { ok: res.ok, status: res.status, data };
  } catch {
    return { ok: false, status: 0, data: null };
  }
}

const enc = encodeURIComponent;

// Carrier side: the token in the link is the only key.
export function uploadInvoice(token, file) {
  const form = new FormData();
  form.append("file", file);
  return call(`/api/upload/${enc(token)}`, { method: "POST", body: form });
}

export function runInvoice(docId) {
  return call(`/api/run/${enc(docId)}`, { method: "POST" });
}

// Live run view: the stages of one invoice, read from run_log.
export function getUploadStatus(token, docId) {
  return call(`/api/upload/${enc(token)}/status/${enc(docId)}`);
}

// Every invoice for this carrier, newest first (an array).
export function getCarrierInvoices(token) {
  return call(`/api/upload/${enc(token)}/invoices`);
}

// Reviewer side: no login in this local demo.
export function listInvoices() {
  return call("/api/invoices");
}
export function getPurchaseOrders() {
  return call("/api/purchase-orders");
}

export function createPurchaseOrder(order) {
  return call("/api/purchase-orders", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(order),
  });
}

export function getInvoice(docId) {
  return call(`/api/invoices/${enc(docId)}`);
}

export function decideInvoice(docId, decision, reason) {
  return call(`/api/invoices/${enc(docId)}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, reason: reason || null }),
  });
}

// Reviewer sends the message to the carrier. The server allows this once, and only for needs_info.
export function sendInfoRequest(docId, message) {
  return call(`/api/invoices/${enc(docId)}/info-request`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
  });
}

export function pdfUrl(docId) {
  return `/api/invoices/${enc(docId)}/pdf`;
}

// A plain-English message for a failed call. The server's own sentence is used when it sent one.
export function errorText(result, fallback) {
  if (result && result.data && typeof result.data.detail === "string") return result.data.detail;
  if (result && result.status === 0) return "We could not reach the server. Check the connection and try again.";
  return fallback;
}
