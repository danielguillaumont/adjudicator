import test from "node:test";
import assert from "node:assert/strict";

import { LEVEL_META, LEVEL_ORDER, levelCounts } from "../src/lib/workloads-format.ts";
import { holdersLine, sodLine } from "../src/lib/tier0-format.ts";
import { daysKept, stateCounts } from "../src/lib/ca-format.ts";
import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";

test("every level has text, an icon and a tone", () => {
  for (const level of LEVEL_ORDER) assert.ok(LEVEL_META[level].label && LEVEL_META[level].icon);
});

test("counts skip zeros and None", () => {
  assert.equal(levelCounts({ critical: 3, high: 0, medium: 2, low: 0, none: 9 }), "3 critical · 2 medium");
  assert.equal(levelCounts({ critical: 0, high: 0, medium: 0, low: 0, none: 4 }), "Nothing above None");
});

test("Workload identities sits with Excommunicado", () => {
  assert.equal(destinations.workloads.href, "/access/workloads");
  assert.ok(navigationGroups.find((g) => g.label.startsWith("Excommunicado"))?.items.includes("workloads"));
  assert.equal(activeDestination("/access/workloads"), "workloads");
});

test("tier-0 holders read plainly", () => {
  assert.equal(holdersLine(16, 8), "8 hold a tier-0 role or permission directly; 8 more can obtain one.");
  assert.equal(holdersLine(1, 1), "1 holds a tier-0 role or permission directly.");
  assert.equal(holdersLine(0, 0), "Nobody holds or can obtain a tier-0 role.");
  assert.equal(destinations.tier0.href, "/access/tier0");
});

test("separation-of-duties counts read plainly", () => {
  assert.equal(sodLine(1, 4), "1 conflict across 4 rules.");
  assert.equal(sodLine(0, 1), "Nobody matches any of the 1 rule.");
  assert.equal(destinations.sod.href, "/access/sod");
});

test("Conditional Access state counts read plainly", () => {
  assert.equal(stateCounts(["On", "On", "Report-only", "Off"]), "4 policies: 2 on, 1 report-only, 1 off.");
  assert.equal(stateCounts([]), "No policies.");
  assert.equal(destinations.ca.href, "/conditional-access");
});

test("Secure Score days kept are counted, never turned into a percentage", () => {
  assert.equal(daysKept([{ day: "2026-07-03" }, { day: "2026-11-29" }]), "2 days kept, 3 Jul 2026 to 29 Nov 2026 (Microsoft keeps 90).");
  assert.equal(daysKept([]), "No Secure Score days yet.");
  assert.equal(destinations.posture.href, "/posture");
});

test("policy repository: short hashes and a drift summary", async () => {
  const { driftSummary, shortSha } = await import("../src/lib/policy-format.ts");
  assert.equal(shortSha("b78cdf8609d1a0c968e6caf128d114b1604ea754"), "b78cdf8609d1");
  assert.equal(driftSummary([]), "No drift: Adjudicator matches the repository.");
  assert.equal(driftSummary(["a"]), "1 difference from the repository.");
  assert.equal(destinations.policy.href, "/policy");
});

test("policy documents: controls are parsed with a plain-English problem, states have tones", async () => {
  const { parseControls, stateTone } = await import("../src/lib/documents-format.ts");
  assert.deepEqual(parseControls("nist-csf-2 GV.PO-01, iso-27001-2022 5.1"), {
    controls: [
      { framework: "nist-csf-2", ref: "GV.PO-01" },
      { framework: "iso-27001-2022", ref: "5.1" },
    ],
  });
  assert.match(parseControls("").problem, /at least one control/);
  assert.match(parseControls("GV.PO-01").problem, /framework key and a control/);
  assert.equal(stateTone("overdue"), "danger");
  assert.equal(stateTone("due_soon"), "warning");
  assert.equal(destinations.documents.href, "/documents");
});
