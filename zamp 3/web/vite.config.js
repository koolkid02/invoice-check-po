import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on 127.0.0.1:5173. Requests to /api are forwarded to the FastAPI backend on 127.0.0.1:8000.
// The proxy target is only dialled when a request arrives, so uvicorn and Vite can start in either order.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": process.env.API_PROXY_TARGET || "http://127.0.0.1:8000",
    },
  },
});
