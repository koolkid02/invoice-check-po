import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import "./styles.css";
import "./ops/ops.css";
import "./ap/review.css";
import "./ap/dashboard.css";
import "./extras.css";
import UploadPage from "./pages/UploadPage.jsx";
import CarrierStatusPage from "./pages/CarrierStatusPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import ReviewPage from "./pages/ReviewPage.jsx";
import PurchaseOrdersPage from "./pages/PurchaseOrdersPage.jsx";
// Carrier pages use a link token as the only key. The reviewer pages have no login (local demo, 127.0.0.1 only).
createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/u/:token" element={<UploadPage />} />
        <Route path="/u/:token/status" element={<CarrierStatusPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/review/:id" element={<ReviewPage />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
        <Route path="/purchase-orders" element={<PurchaseOrdersPage />} />
      </Routes>
    </BrowserRouter>
  </React.StrictMode>
);
