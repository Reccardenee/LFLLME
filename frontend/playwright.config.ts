import { defineConfig, devices } from "@playwright/test";
import { randomUUID } from "node:crypto";
import { tmpdir } from "node:os";
import { join } from "node:path";

const database = join(tmpdir(), `lfllme-playwright-${randomUUID()}.db`).replace(/\\/g, "/");

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 1 : undefined,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: "http://localhost:4173",
    trace: "on-first-retry",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
  ],
  webServer: [
    {
      command: 'npx vite preview --port 4173 --strictPort',
      url: "http://localhost:4173",
      reuseExistingServer: false,
      stdout: "pipe",
      timeout: 30_000,
    },
    {
      command: 'python -m alembic upgrade head && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000',
      cwd: "../backend",
      url: "http://localhost:8000/health",
      reuseExistingServer: false,
      env: {
        DATABASE_URL: process.env.LFLLME_E2E_DATABASE_URL ?? `sqlite+pysqlite:///${database}`,
        ENV: "development",
        LLM_DEFAULT_PROVIDER: "mock",
        RESEARCH_PROVIDER: "mock",
        PYTHONDONTWRITEBYTECODE: "1",
      },
      stdout: "pipe",
      timeout: 30_000,
    },
  ],
});
