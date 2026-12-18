import { defineConfig, devices } from "@playwright/test";

// Local: production build (vite build + vite preview) in front of the FastAPI app on a local Postgres.
// Live: E2E_BASE_URL=https://upwork-demo-w1265-m-brief-triage.vercel.app npx playwright test
const live = process.env.E2E_BASE_URL;
const db = process.env.E2E_DATABASE_URL ?? "postgresql://postgres@localhost:55432/brief_triage";

export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  retries: live ? 1 : 0,
  workers: live ? 2 : 4,
  use: { baseURL: live ?? "http://localhost:4173", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } }, testIgnore: /mobile\.spec/ },
    { name: "mobile-390", use: { ...devices["Desktop Chrome"], viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }, testMatch: /mobile\.spec/ },
  ],
  webServer: live
    ? undefined
    : [
        { command: `DATABASE_URL=${db} DEMO_HANDLE_SECRET=e2e-local-signing-secret-0123456789 COOKIE_SECURE=0 .venv/bin/uvicorn app.main:app --app-dir backend --port 8000`, port: 8000, reuseExistingServer: true },
        { command: "npm run build && npx vite preview --port 4173 --strictPort", port: 4173, reuseExistingServer: true, timeout: 120_000 },
      ],
});
