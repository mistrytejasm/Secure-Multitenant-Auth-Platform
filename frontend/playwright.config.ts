import { defineConfig } from "@playwright/test";

/**
 * Browser end-to-end tests. Expects the stack to be running:
 *   docker compose up -d postgres redis mailpit
 *   (backend)  uvicorn app.main:app --port 8000
 *   (frontend) npm run dev -- --host 127.0.0.1
 * Uses the locally installed Chrome (no browser download needed).
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:5173",
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    viewport: { width: 1360, height: 860 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
