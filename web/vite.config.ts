import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` only: forward API calls to the api container's published port.
// In the real setup nginx does this, on one origin.
const api = "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/sensors": api, "/alerts": api, "/simulator": api, "/auth": api, "/audit": api,
      "/health": api, "/live": { target: api, ws: true },
    },
  },
});
