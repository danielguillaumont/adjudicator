import path from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * Checks the built GitHub Pages site (_pages/adjudicator/, from scripts/site/build_site.py)
 * as GitHub serves it: static files under /adjudicator/, no backend at all.
 * `npm run test:site` after building the site.
 */
const PORT = 4173;
const PAGES = process.env.ADJ_PAGES_DIR ?? path.join(__dirname, "..", "..", "_pages");
const python = process.env.ADJ_SITE_PYTHON ?? (process.platform === "win32" ? "python" : "python3");

export default defineConfig({
  testDir: "./site-e2e",
  timeout: 60_000,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["list"], ["html", { open: "never", outputFolder: "playwright-report-site" }]] : "list",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}),
  },
  webServer: {
    command: `"${python}" -m http.server ${PORT} --bind 127.0.0.1 --directory "${PAGES}"`,
    url: `http://127.0.0.1:${PORT}/adjudicator/`,
    timeout: 60_000,
    reuseExistingServer: false,
  },
});
