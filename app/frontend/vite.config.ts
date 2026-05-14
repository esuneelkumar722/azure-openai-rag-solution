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
    // During local dev, proxy API calls to the FastAPI backend
    proxy: {
      "/chat": "http://localhost:8000",
      "/config": "http://localhost:8000",
      "/health": "http://localhost:8000",
      "/content": "http://localhost:8000",
      "/upload": "http://localhost:8000",
      "/documents": "http://localhost:8000",
      "/speech": "http://localhost:8000",
      "/feedback": "http://localhost:8000",
      "/history": "http://localhost:8000",
      "/auth_setup": "http://localhost:8000",
    },
  },
});
