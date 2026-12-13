import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

// The published site as GitHub Pages serves it: the explainer, the sample writ and the
// read-only demo, all static, under /adjudicator/. Every page must load with no console
// error (a CSP block is one), no request leaving the origin, and no axe violation at all,
// at any impact (WCAG 2.2 A/AA plus best practices). That is this repo's stand-in for a
// Lighthouse accessibility score: stricter, and it runs in CI without a network.

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
const TENANT = "Harbourline Dental Group (fictional)";

type Watch = { errors: string[]; foreign: string[] };

function watch(page: Page): Watch {
  const seen: Watch = { errors: [], foreign: [] };
  page.on("console", (message) => {
    if (message.type() === "error") seen.errors.push(message.text());
  });
  page.on("pageerror", (error) => seen.errors.push(error.message));
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.protocol !== "data:" && url.origin !== "http://127.0.0.1:4173") seen.foreign.push(request.url());
  });
  return seen;
}

async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
}

async function noAxeViolations(page: Page, name: string): Promise<void> {
  const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  const summary = result.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe violations on ${name}`).toEqual([]);
}

function clean(seen: Watch, name: string): void {
  expect(seen.errors, `console errors on ${name}`).toEqual([]);
  expect(seen.foreign, `requests leaving the site on ${name}`).toEqual([]);
}

test.describe("explainer", () => {
  test("the landing page loads cleanly, in both themes, with no accessibility violations", async ({ page }) => {
    const seen = watch(page);
    await page.goto("/adjudicator/");
    await settle(page);
    await expect(page.getByRole("heading", { level: 1, name: "Adjudicator" })).toBeVisible();
    await expect(page.getByText("Prove it was secure all quarter, not just today.")).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    // The ticker's version is filled in at build time.
    await expect(page.getByLabel("Build status")).toContainText(/BUILD · v\d+\.\d+\.\d+/);
    // Every measured number has a value and a source.
    const stats = page.locator(".stats li");
    expect(await stats.count()).toBeGreaterThanOrEqual(6);
    await expect(stats.locator(".stat-source").first()).toHaveAttribute("href", /^https:\/\/github\.com\/danielguillaumont\/adjudicator\//);
    await noAxeViolations(page, "landing (dark)");

    await page.getByRole("button", { name: "Light theme" }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    await expect(page.getByRole("button", { name: "Light theme" })).toHaveAttribute("aria-pressed", "true");
    await noAxeViolations(page, "landing (light)");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
    clean(seen, "landing");
  });

  test("the landing page works at phone width without horizontal scrolling", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const seen = watch(page);
    await page.goto("/adjudicator/");
    await settle(page);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await noAxeViolations(page, "landing (phone)");
    clean(seen, "landing (phone)");
  });

  test("the keyboard reaches the skip link first and the main CTAs", async ({ page }) => {
    await page.goto("/adjudicator/");
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
    for (const name of ["Live demo", "GitHub", "Sample evidence pack"]) {
      await expect(page.getByRole("main").getByRole("link", { name, exact: true }).first()).toBeVisible();
    }
  });

  test("the sample writ page offers the zip, the report and the verify steps", async ({ page }) => {
    const seen = watch(page);
    await page.goto("/adjudicator/sample-writ/");
    await settle(page);
    await expect(page.getByRole("heading", { level: 1, name: "Sample writ (evidence pack)" })).toBeVisible();
    await expect(page.getByRole("link", { name: /Download the writ/ })).toHaveAttribute("href", /\.zip$/);
    await expect(page.getByText(/^Writ verified: \d+ files match the signed manifest/)).toBeVisible();
    await expect(page.locator(".facts")).toContainText(/[0-9a-f]{16}/);
    const zip = await page.request.get(`/adjudicator/sample-writ/${await page.getByRole("link", { name: /Download the writ/ }).getAttribute("href")}`);
    expect(zip.ok()).toBeTruthy();
    const report = await page.request.get("/adjudicator/sample-writ/summary.html");
    expect(report.ok()).toBeTruthy();
    await noAxeViolations(page, "sample writ");
    clean(seen, "sample writ");
  });
});

test.describe("read-only demo", () => {
  async function open(page: Page, path: string, heading: string | RegExp): Promise<void> {
    await page.goto(`/adjudicator/demo${path}`);
    await settle(page);
    await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
    await expect(page.getByRole("region", { name: "About this demo" })).toContainText("Fictional data · read-only demo");
    await expect(page.getByText(/isn't recorded in the read-only demo|Can't load/)).toHaveCount(0);
  }

  test("the overview loads from recorded data, with no accessibility violations", async ({ page }) => {
    const seen = watch(page);
    await open(page, "/", "Security evidence for Microsoft 365");
    // In the page itself: the tenant switcher's hidden <option>s also carry the name.
    await expect(page.getByRole("main").getByText(TENANT).first()).toBeVisible();
    await noAxeViolations(page, "demo overview");
    clean(seen, "demo overview");
  });

  const screens: [string, string, string | RegExp, string | RegExp][] = [
    ["docket drift", "/dockets/?framework=nist-csf-2&control=PR.AA-03&at=2026-10-02", /Dockets/, "Failing"],
    ["frameworks", "/frameworks/", "Frameworks", "Review suggestions"],
    ["ledger", "/ledger/", /Ledger/, "Verified"],
    ["writs", "/writs/", /Writs/, "Read-only demo — run it locally to try this."],
    ["evidence requests", "/requests/", "Requests", "Quarterly IT controls review (fictional)"],
    ["access reviews", "/access/campaigns/", /Access reviews|Campaigns/, "Autumn access review"],
    ["identity snapshots", "/access/snapshots/", /snapshots/i, TENANT],
    ["alerts", "/alerts/", "Alerts", "Read-only demo — run it locally to try this."],
    ["import", "/import/", /Import/, "Read-only demo — run it locally to try this."],
  ];
  for (const [name, path, heading, text] of screens) {
    test(`${name} works without a backend`, async ({ page }) => {
      const seen = watch(page);
      await open(page, path, heading);
      await expect(page.getByRole("main").getByText(text).first()).toBeVisible();
      clean(seen, name);
    });
  }

  test("a run diff and an access review open from their lists", async ({ page }) => {
    const seen = watch(page);
    await open(page, "/runs/", /Runs/);
    await page.getByRole("main").getByRole("listitem").getByRole("button").nth(1).click();
    await settle(page);
    await expect(page).toHaveURL(/run=/);
    await expect(page.getByText(/isn't recorded in the read-only demo/)).toHaveCount(0);

    await open(page, "/access/campaigns/", /Access reviews|Campaigns/);
    await page.getByRole("link", { name: "Autumn access review" }).first().click();
    await settle(page);
    await expect(page.getByRole("heading", { level: 1, name: "Autumn access review" })).toBeVisible();
    await expect(page.getByText(/isn't recorded in the read-only demo/)).toHaveCount(0);
    clean(seen, "run diff and access review");
  });

  test("writes are disabled and say why; nothing submits", async ({ page }) => {
    const seen = watch(page);
    const writes: string[] = [];
    page.on("request", (request) => {
      if (request.method() !== "GET" && request.method() !== "HEAD") writes.push(`${request.method()} ${request.url()}`);
    });
    await open(page, "/access/campaigns/settings/", /settings/i);
    const gate = page.getByTestId("read-only-demo").first();
    await expect(gate).toContainText("Read-only demo — run it locally to try this.");
    await expect(gate.locator("fieldset")).toHaveAttribute("disabled", "");
    await expect(gate.getByRole("button").first()).toBeDisabled();
    expect(writes).toEqual([]);
    clean(seen, "settings");
  });
});
