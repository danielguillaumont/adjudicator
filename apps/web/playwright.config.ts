import os from "node:os";
import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against a real API (seeded with the fictional demo in a
 * temporary folder) and the production web build. Build first: `npm run build`.
 *
 * ADJ_E2E_PYTHON points at the API's Python (default: the repo venv).
 * PW_CHANNEL=chrome uses an installed Chrome instead of Playwright's Chromium.
 */
const API_PORT = 8499;
const WEB_PORT = 3100;
const isWindows = process.platform === "win32";
const python =
  process.env.ADJ_E2E_PYTHON ?? (isWindows ? "../api/.venv/Scripts/python.exe" : "../api/.venv/bin/python");
// Where the throwaway API says its database is (used only by the release GIF).
export const E2E_STATE_FILE = path.join(os.tmpdir(), `adjudicator-e2e-${API_PORT}.json`);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
  },
  projects: [
    // Every end-to-end test, including axe checks and identity-verified screen loads.
    { name: "e2e", testIgnore: /(release-gif|record-demo|bench-review)\.spec\.ts/ },
    // `npm run bench:review`: times the review screen with a saved 2,000-identity review (docs/benchmarks.md).
    { name: "bench", testMatch: /bench-review\.spec\.ts/ },
    // `npm run screenshots`: the same screen checks, also saving docs/screenshots/*.png.
    { name: "capture", testMatch: /screens\.spec\.ts/ },
    // `npm run release-gif`: frames for docs/excommunicado.gif (adds a fictional later snapshot).
    { name: "release-gif", testMatch: /release-gif\.spec\.ts/ },
    // `npm run record-demo`: the read-only demo's data (public/demo-data/), from this seeded API.
    { name: "record-demo", testMatch: /record-demo\.spec\.ts/ },
  ],
  webServer: [
    {
      command: `"${python}" ../../scripts/e2e/serve_api.py --port ${API_PORT}`,
      url: `http://127.0.0.1:${API_PORT}/api/health`,
      env: {
        ADJ_E2E_STATE_FILE: E2E_STATE_FILE,
        // CI records the demo against PostgreSQL; locally it's a throwaway SQLite file.
        ...(process.env.ADJ_E2E_DATABASE_URL ? { ADJ_E2E_DATABASE_URL: process.env.ADJ_E2E_DATABASE_URL } : {}),
      },
      timeout: 180_000,
      reuseExistingServer: false,
      stdout: "pipe",
    },
    {
      command: `npx next start -H 127.0.0.1 -p ${WEB_PORT}`,
      url: `http://127.0.0.1:${WEB_PORT}/`,
      timeout: 120_000,
      reuseExistingServer: false,
      env: { ADJ_API_URL: `http://127.0.0.1:${API_PORT}` },
    },
  ],
});
