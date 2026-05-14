import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist",
  },
  test: {
    environment: "jsdom",
    globals: true,
  },
  server: {
    // During local dev, proxy backend API calls to the FastAPI process.
    // All HTTP endpoints are mounted under the /v1 prefix; the frontend
    // is served same-origin in production so no proxying is needed there.
    proxy: {
      "/v1": "http://localhost:8000",
    },
  },
});
