import { createHash } from "node:crypto";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";

import { expect, type Page, type Response, test } from "@playwright/test";

import { demoKey } from "../src/lib/demo-mode";
import { timelinePeriod } from "../src/lib/timeline-format";

// Records the read-only demo's data (public/demo-data/) from a real, seeded API:
// every screen is opened in the normal build, and every API response the screens
// make is saved under the key the static demo looks it up by (src/lib/demo-mode.ts).
// Nothing is hand-written. Run with `npm run record-demo` after a build made with
// ADJ_DEMO_NOW set (the same value the static build gets); see scripts/site/README.md.

const OUT = path.join(__dirname, "..", "public", "demo-data");
const DEMO_NOW = process.env.ADJ_DEMO_NOW;
const WEB_ORIGIN = "http://127.0.0.1:3100";

type Recorded = { status: number; body: unknown };
const recorded = new Map<string, Recorded>();

function keyFor(response: Response): string | null {
  const url = new URL(response.url());
  if (url.origin !== WEB_ORIGIN || !url.pathname.startsWith("/api/")) return null;
  const method = response.request().method();
  if (method !== "GET" && !(method === "POST" && url.pathname === "/api/access/campaigns/preview")) return null;
  return demoKey(`${url.pathname.slice(4)}${url.search}`, method, response.request().postData());
}

function listen(page: Page): void {
  page.on("response", async (response) => {
    const key = keyFor(response);
    if (!key) return;
    try {
      const text = await response.text();
      recorded.set(key, { status: response.status(), body: text ? JSON.parse(text) : null });
    } catch {
      // a non-JSON or aborted response: not part of the demo
    }
  });
}

async function visit(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
}

/** GET through the web app (so the response listener records it), in parallel batches. */
async function fetchAll(page: Page, paths: string[]): Promise<void> {
  for (let i = 0; i < paths.length; i += 25) {
    const batch = paths.slice(i, i + 25);
    await page.evaluate(
      async (list) => {
        await Promise.all(list.map((p) => fetch(`/api${p}`).then((r) => r.text())));
      },
      batch,
    );
  }
  await page.waitForLoadState("networkidle");
}

async function api<T>(page: Page, p: string): Promise<T> {
  const response = await page.request.get(`/api${p}`);
  expect(response.ok(), `GET /api${p}`).toBeTruthy();
  return (await response.json()) as T;
}

const enc = encodeURIComponent;

test("record the read-only demo's data", async ({ page }) => {
  test.setTimeout(20 * 60_000);
  expect(DEMO_NOW, "Set ADJ_DEMO_NOW (and build with it) before recording").toBeTruthy();
  const endDay = new Date(DEMO_NOW as string).toISOString().slice(0, 10);
  listen(page);

  // 1. Every screen as it first loads.
  for (const url of [
    "/",
    "/portfolio",
    "/import",
    "/runs",
    "/runs?tool=maester",
    "/runs?tool=scubagear",
    "/dockets",
    "/drift",
    "/witnesses",
    "/ledger",
    "/writs",
    "/requests",
    "/frameworks",
    "/access/snapshots",
    "/access/campaigns",
    "/access/workloads",
    "/access/tier0",
    "/access/sod",
    "/conditional-access",
    "/posture",
    "/policy",
    "/documents",
    "/access/campaigns/new",
    "/access/campaigns/settings",
    "/collection",
    "/alerts",
  ]) {
    await visit(page, url);
  }
  await page.goto("/login");
  await page.waitForLoadState("networkidle");

  // 2. Runs: each run and its drift against the previous run.
  const runs = await api<{ id: string }[]>(page, "/runs?limit=500");
  await fetchAll(page, runs.flatMap((r) => [`/runs/${enc(r.id)}`, `/runs/${enc(r.id)}/diff`]));

  // 3. Frameworks, their dockets and every control (with its 90-day timeline).
  const frameworks = await api<{ key: string }[]>(page, "/frameworks");
  const period = timelinePeriod(endDay);
  const timeline = new URLSearchParams(period).toString();
  for (const { key } of frameworks) {
    await fetchAll(page, [`/frameworks/${enc(key)}`, `/dockets/${enc(key)}`]);
    const summary = await api<{ controls: { ref: string }[] }>(page, `/dockets/${enc(key)}`);
    await fetchAll(
      page,
      summary.controls.flatMap((c) => [
        `/dockets/${enc(key)}/controls/${enc(c.ref)}`,
        `/dockets/${enc(key)}/controls/${enc(c.ref)}/timeline?${timeline}`,
      ]),
    );
    await visit(page, `/dockets?framework=${enc(key)}`);
  }
  // The README's "as it was" example: PR.AA-03 on 2 October.
  await visit(page, "/dockets?framework=nist-csf-2&control=PR.AA-03");
  await visit(page, "/dockets?framework=nist-csf-2&control=PR.AA-03&at=2026-10-02");

  // 4. The ledger: each entry type, and every older page.
  const first = await api<{ entryTypes: Record<string, string> }>(page, "/ledger?limit=50");
  for (const entryType of ["", ...Object.keys(first.entryTypes)]) {
    let before: number | null = null;
    do {
      const params = new URLSearchParams();
      if (entryType) params.set("entryType", entryType);
      if (before) params.set("beforeSeq", String(before));
      params.set("limit", "50");
      const p = `/ledger?${params.toString()}`;
      await fetchAll(page, [p]);
      before = (await api<{ nextBeforeSeq: number | null }>(page, p)).nextBeforeSeq;
    } while (before);
  }

  // 5. Identity snapshots and every pair of them.
  const snapshots = (await api<{ snapshots: { id: string }[] }>(page, "/identity/snapshots")).snapshots;
  for (const s of snapshots) {
    await visit(page, `/access/snapshots?snapshot=${enc(s.id)}`);
    for (const other of snapshots) {
      if (other.id !== s.id) await fetchAll(page, [`/identity/diff?${new URLSearchParams({ from: other.id, to: s.id })}`]);
    }
  }

  // 5b. Conditional Access as it stood on each snapshot (v5 M1).
  const ca = await api<{ snapshots: { id: string }[] }>(page, "/ca");
  await fetchAll(page, ca.snapshots.map((s) => `/ca?${new URLSearchParams({ snapshotId: s.id })}`));

  // 6. Every access review (campaign).
  const campaigns = (await api<{ campaigns: { id: string }[] }>(page, "/access/campaigns")).campaigns;
  for (const c of campaigns) {
    await visit(page, `/access/campaigns/review?campaign=${enc(c.id)}`);
  }

  // 7. Each tenant chosen in the switcher (v2 M4). Everything above is "All tenants"
  // (no tenantId). Opening /?tenant= makes the app remember that tenant, so every
  // request below carries its tenantId. Controls are recorded for NIST CSF 2.0 and CIS
  // only, to keep the demo bundle small.
  const tenants = await api<{ id: string; displayName: string }[]>(page, "/tenants");
  for (const tenant of tenants) {
    const scoped = (p: string) => `${p}${p.includes("?") ? "&" : "?"}tenantId=${enc(tenant.id)}`;
    await visit(page, `/?tenant=${enc(tenant.id)}`);
    for (const url of [
      "/portfolio",
      "/import",
      "/runs",
      "/runs?tool=maester",
      "/runs?tool=prowler",
      "/runs?tool=tcm",
      "/dockets",
      "/drift",
      "/witnesses",
      "/ledger",
      "/writs",
      "/requests",
      "/access/snapshots",
      "/access/campaigns",
      "/access/workloads",
      "/access/tier0",
      "/access/sod",
      "/conditional-access",
      "/posture",
      "/policy",
      "/documents",
      "/collection",
      "/alerts",
    ]) {
      await visit(page, url);
    }
    const tenantRuns = await api<{ id: string }[]>(page, scoped("/runs?limit=500"));
    await fetchAll(page, tenantRuns.flatMap((r) => [scoped(`/runs/${enc(r.id)}`), scoped(`/runs/${enc(r.id)}/diff`)]));
    for (const { key } of frameworks) {
      await fetchAll(page, [scoped(`/dockets/${enc(key)}`)]);
      await visit(page, `/dockets?framework=${enc(key)}`);
      if (key !== "nist-csf-2" && key !== "cis-m365") continue;
      const summary = await api<{ controls: { ref: string }[] }>(page, scoped(`/dockets/${enc(key)}`));
      await fetchAll(
        page,
        summary.controls.flatMap((c) => [
          scoped(`/dockets/${enc(key)}/controls/${enc(c.ref)}`),
          scoped(`/dockets/${enc(key)}/controls/${enc(c.ref)}/timeline?${timeline}`),
        ]),
      );
    }
  }

  // Write the bundle: an index of keys and one file per response.
  rmSync(OUT, { recursive: true, force: true });
  mkdirSync(path.join(OUT, "d"), { recursive: true });
  const entries: Record<string, string> = {};
  for (const [key, value] of [...recorded.entries()].sort(([a], [b]) => (a < b ? -1 : 1))) {
    const file = `d/${createHash("sha256").update(key).digest("hex").slice(0, 20)}.json`;
    writeFileSync(path.join(OUT, file), JSON.stringify(value));
    entries[key] = file;
  }
  writeFileSync(path.join(OUT, "index.json"), JSON.stringify({ recordedAt: DEMO_NOW, entries }, null, 1));
  console.log(`Recorded ${Object.keys(entries).length} responses into public/demo-data/`);
  expect(Object.keys(entries).length).toBeGreaterThan(100);
});
