import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

/**
 * The studio app is served by FastAPI from `dist/`, under `/ui/`.
 * `npm run dev` proxies the API to a locally running `make studio` on :8099.
 */
export default defineConfig({
  base: "/ui/",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  test: {
    environment: "jsdom",
    globals: true,
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test-setup.ts"],
  },
  server: {
    host: "0.0.0.0",
    port: 5173,
    proxy: {
      "/v1": "http://127.0.0.1:8099",
      "/healthz": "http://127.0.0.1:8099",
    },
  },
});
