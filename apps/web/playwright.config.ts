import { defineConfig, devices } from "@playwright/test";

// Paths are relative to this config file (apps/web).
const apiCommand =
  process.env.E2E_API_CMD ??
  "../../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 60_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: [
    {
      command: apiCommand,
      cwd: "../api",
      env: {
        DEBUG: "true",
        DEMO_MODE: "true",
        LLM_PROVIDER: "mock",
        LLM_FALLBACK_TO_MOCK: "true",
        ...(process.env.JWT_SECRET
          ? {}
          : { JWT_SECRET: "e2e-secret-at-least-32-characters!" }),
      },
      url: "http://127.0.0.1:8000/health",
      reuseExistingServer: true,
      timeout: 120_000,
    },
    {
      command: "npm run dev",
      cwd: "../..",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
