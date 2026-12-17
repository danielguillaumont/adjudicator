import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { type Page, expect, test } from "@playwright/test";

import { type ScreenExpectation, classifyReadiness, readScreenState } from "./readiness";

const TENANT = "Harbourline Dental Group (fictional)";
const SHOTS = path.resolve(__dirname, "../../../docs/screenshots");
const VIEWPORTS = [
  { suffix: "", width: 1440, height: 1000 },
  { suffix: "-mobile", width: 390, height: 844 },
] as const;

// `scrollTo`: a test ID to bring into view before the screenshot, for screens whose subject is below the fold.
type Screen = ScreenExpectation & { name: string; url: (page: Page) => Promise<string>; scrollTo?: string };

const fixed = (url: string) => async () => url;

const SCREENS: Screen[] = [
  {
    name: "overview",
    url: fixed("/"),
    path: "/",
    heading: "Security evidence for Microsoft 365",
    markers: [TENANT, "Posture by framework", "Latest runs", "Recent drift"],
  },
  {
    name: "import",
    url: fixed("/import"),
    path: "/import",
    heading: "Import results",
    markers: [TENANT, "ScubaGear", "Maester"],
  },
  {
    name: "runs",
    // The most recent run that changed something, so the diff has content.
    url: async (page) => {
      // As of the demo's last day, so the 30-day drift window doesn't empty as time passes.
      const response = await page.request.get("/api/overview?at=2026-11-30T00:00:00Z");
      const overview = (await response.json()) as { drift: { runId: string; tool: string }[] };
      const run = overview.drift.find((d) => d.tool === "maester") ?? overview.drift[0];
      expect(run, "the demo seed has drift to show").toBeTruthy();
      return `/runs?run=${run.runId}`;
    },
    path: "/runs",
    heading: "Runs",
    markers: [TENANT, "Changes since", "Other changes", "Results"],
  },
  {
    name: "dockets",
    url: fixed("/dockets?framework=nist-csf-2&control=PR.AA-03"),
    path: "/dockets",
    heading: "Dockets",
    markers: [TENANT, "Users, services, and hardware are authenticated", "Over the period", "Mapped checks", "Ruling"],
  },
  {
    // The README hero: the day the demo's MFA drift starts, with the ruling it made stale.
    name: "docket-drift",
    url: fixed("/dockets?framework=nist-csf-2&control=PR.AA-03&at=2026-10-02"),
    path: "/dockets",
    heading: "Dockets",
    markers: [TENANT, "Viewing statuses as of", "MT.1007 failed in the run on 2026-10-02", "changed from pass to fail"],
  },
  {
    // v2: every tenant on one screen, the ones needing attention first.
    name: "portfolio",
    url: fixed("/portfolio"),
    path: "/portfolio",
    heading: "Portfolio",
    markers: [TENANT, "Larchmont Legal LLP (fictional)", "Ostrander Precision Manufacturing (fictional)", "Open this tenant"],
  },
  {
    // v2: a fictional control where Prowler and Maester disagree (admin MFA, report-only policy).
    name: "docket-conflicting",
    url: async (page) => {
      const response = await page.request.get("/api/tenants");
      const tenants = (await response.json()) as { id: string; displayName: string }[];
      const ostrander = tenants.find((t) => t.displayName.startsWith("Ostrander"));
      expect(ostrander, "the demo seed has the Ostrander tenant").toBeTruthy();
      return `/dockets?framework=cis-m365&control=5.2.2.1&at=2026-11-29&tenant=${ostrander?.id}`;
    },
    path: "/dockets",
    heading: "Dockets",
    markers: ["Ostrander Precision Manufacturing (fictional)", "Sources disagree on", "Witnesses (sources)", "Neither result takes precedence"],
  },
  {
    // v2: Microsoft TCM drift, kept after Microsoft deletes it.
    name: "drift",
    url: fixed("/drift"),
    path: "/drift",
    heading: "Configuration drift",
    markers: [TENANT, "No longer reported", "Fixed", "Monitors"],
  },
  {
    name: "witnesses",
    url: fixed("/witnesses"),
    path: "/witnesses",
    heading: "Disagreements",
    markers: ["settings are compared across tools"],
  },
  {
    name: "ledger",
    url: fixed("/ledger"),
    path: "/ledger",
    heading: "Ledger",
    markers: ["Run imported", "verified", "Checkpoints"],
  },
  {
    // v4: who holds or can obtain a tier-0 role, and the route.
    name: "tier0",
    url: fixed("/access/tier0"),
    path: "/access/tier0",
    heading: "Paths to tier 0",
    markers: ["Snapshot of", "Global Administrator"],
  },
  {
    // v5: policy documents with review dates; the overdue one makes controls Stale.
    name: "documents",
    url: fixed("/documents"),
    path: "/documents",
    heading: "Policy documents",
    markers: ["Information security policy", "Overdue", "Access control standard", "reviewed quarterly"],
  },
  {
    // v5: the policy repository, its ledgered syncs and drift from it.
    name: "policy",
    url: fixed("/policy"),
    path: "/policy",
    heading: "Policy repository",
    markers: ["(nist-csf-2 PR.AA-03): added in Adjudicator, not in the repository.", "Compliance reviewer (fictional)", "Merge pull request #2", "Freshness nist-csf-2 GV.PO-01: 7 → 90 days."],
  },
  {
    // v5: sign-in methods and Microsoft's Secure Score, kept past 90 days.
    name: "posture",
    url: fixed("/posture"),
    path: "/posture",
    heading: "Sign-in methods and Secure Score",
    markers: ["SMS: off.", "SMS: on → off", "Microsoft Secure Score: 405.25 of 612 points", "150 days kept"],
  },
  {
    // v5: Conditional Access in plain English, with the 1 October change.
    name: "conditional-access",
    url: fixed("/conditional-access"),
    path: "/conditional-access",
    heading: "Conditional Access",
    markers: ["Require MFA for all users", "On → Off", "Off → On"],
  },
  {
    // v4: toxic combinations from rules-as-data.
    name: "sod",
    url: fixed("/access/sod"),
    path: "/access/sod",
    heading: "Separation of duties",
    markers: ["Snapshot of", "SOD-ENTRA-01"],
  },
  {
    // v4: apps and service principals with a named risk level and reasons.
    name: "workloads",
    url: fixed("/access/workloads"),
    path: "/access/workloads",
    heading: "Workload identities",
    markers: ["Snapshot of", "Whether an app is still used is unknown"],
  },
  {
    // v3: an auditor's evidence request list, answered from the ledger.
    name: "requests",
    url: fixed("/requests"),
    path: "/requests",
    heading: "Requests",
    markers: ["Quarterly IT controls review (fictional)", "Answered with", "REQ-01"],
  },
  {
    name: "writs",
    url: fixed("/writs"),
    path: "/writs",
    heading: "Writs",
    markers: [TENANT, "Export a writ (evidence pack)", "Signing key", "Download writ"],
  },
  {
    // The writ's summary.html, served unsigned as a preview with the same content.
    name: "writ-summary",
    url: fixed("/api/writs/summary?framework=nist-csf-2&from=2026-09-01&to=2026-11-29"),
    path: "/api/writs/summary",
    heading: "NIST Cybersecurity Framework",
    markers: [TENANT, "Status at the end of the period", "Rulings (attestations)", "Verify this writ"],
  },
  {
    // Excommunicado (access reviews): the newest snapshot, with the new Global Admin in the diff.
    name: "access-snapshots",
    url: fixed("/access/snapshots"),
    path: "/access/snapshots",
    heading: "Identity snapshots",
    markers: [TENANT, "Access changes, 15 Oct 2026 → 27 Nov 2026", "Privileged roles", "Global Administrator", "Guests by home domain"],
  },
  {
    // Excommunicado: review coverage and the list of access reviews (campaigns).
    name: "access-campaigns",
    url: fixed("/access/campaigns"),
    path: "/access/campaigns",
    heading: "Campaigns",
    markers: ["Review coverage", "Needs a review", "Autumn access review"],
  },
  {
    // The demo's completed access review: summary, evidence, revocations and an item with its recommendations.
    name: "access-review",
    url: async (page) => {
      const response = await page.request.get("/api/access/campaigns");
      const list = (await response.json()) as { campaigns: { id: string; name: string }[] };
      const autumn = list.campaigns.find((c) => c.name === "Autumn access review");
      expect(autumn, "the demo seed has a completed access review").toBeTruthy();
      return `/access/campaigns/review?campaign=${autumn?.id}`;
    },
    path: "/access/campaigns/review",
    heading: "Autumn access review",
    markers: ["Completed 20 Oct 2026: 54 kept, 8 to revoke", "Evidence for", "Recommendations", "Revoked (verified)"],
  },
  {
    // v4: the same review, at its risk-ranked queue: High and Elevated first, each with its reasons.
    name: "access-review-queue",
    url: async (page) => {
      const response = await page.request.get("/api/access/campaigns");
      const list = (await response.json()) as { campaigns: { id: string; name: string }[] };
      const autumn = list.campaigns.find((c) => c.name === "Autumn access review");
      expect(autumn, "the demo seed has a completed access review").toBeTruthy();
      return `/access/campaigns/review?campaign=${autumn?.id}`;
    },
    path: "/access/campaigns/review",
    heading: "Autumn access review",
    markers: ["sets the queue order; not a probability", "Recommendations"],
    scrollTo: "review-items",
  },
  {
    name: "access-new",
    url: fixed("/access/campaigns/new"),
    path: "/access/campaigns/new",
    heading: "New access review",
    markers: ["What to review", "flagged by a rule"],
  },
  {
    name: "access-settings",
    url: fixed("/access/campaigns/settings"),
    path: "/access/campaigns/settings",
    heading: "Review settings",
    markers: ["Recognised partner domains", "Break-glass accounts", "Global Administrator limit"],
  },
  {
    name: "collection",
    url: fixed("/collection"),
    path: "/collection",
    heading: "Collection",
    markers: ["New ingest token", "Ingest tokens", "Run the collector", "Invoke-AdjudicatorCollection.ps1"],
  },
  {
    // Current alerts (a dry run), channels and the form. Which alerts show depends
    // on what other tests reviewed, so the markers don't name one.
    name: "alerts",
    url: fixed("/alerts"),
    path: "/alerts",
    heading: "Alerts",
    markers: ["Current alerts", "A dry run: nothing is sent from this list", "Channels", "Add a channel"],
  },
  {
    name: "frameworks",
    url: fixed("/frameworks"),
    path: "/frameworks",
    heading: "Frameworks",
    markers: ["Review suggestions", "NIST Cybersecurity Framework controls"],
  },
];

async function waitUntilReady(page: Page, screen: Screen): Promise<void> {
  let last = "";
  await expect
    .poll(
      async () => {
        const result = classifyReadiness(await page.evaluate(readScreenState), screen);
        last = `${result.reason}: ${result.detail}`;
        return result.ready;
      },
      { timeout: 30_000, message: `${screen.name} never became ready` },
    )
    .toBe(true)
    .catch((error: Error) => {
      throw new Error(`${error.message} (${last})`);
    });
}

for (const viewport of VIEWPORTS) {
  for (const screen of SCREENS) {
    test(`${screen.name}${viewport.suffix}: identity-verified, accessible`, async ({ page }, info) => {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.goto(await screen.url(page));
      await waitUntilReady(page, screen);

      const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
      expect(scrollWidth, "no horizontal page scroll").toBeLessThanOrEqual(viewport.width);

      const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
      const serious = axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
      expect(
        serious.map((v) => `${v.id}: ${v.help} (${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join("; ")})`),
      ).toEqual([]);

      if (info.project.name === "capture") {
        if (screen.scrollTo) await page.getByTestId(screen.scrollTo).scrollIntoViewIfNeeded();
        await page.screenshot({ path: path.join(SHOTS, `${screen.name}${viewport.suffix}.png`), fullPage: false });
      }
    });
  }
}
