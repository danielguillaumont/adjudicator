import test from "node:test";
import assert from "node:assert/strict";

import {
  asOf,
  FILTER_ORDER,
  STATUS_META,
  checkCoverage,
  evidenceProblem,
  exceptionProblem,
  expiryFromDate,
  filterControls,
  filterCount,
  rulingProblem,
} from "../src/lib/dockets-format.ts";
import { linkedSummary } from "../src/lib/ledger-format.ts";
import { activeDestination, navigationGroups } from "../src/lib/primary-navigation.ts";

const rows = [
  { ref: "PR.AA-03", title: "Users, services, and hardware are authenticated", status: { status: "failing", stale: false } },
  { ref: "PR.AA-05", title: "Access permissions are managed", status: { status: "satisfied", stale: true } },
  { ref: "GV.PO-01", title: "Policy is established", status: { status: "no_evidence", stale: false } },
];

test("every status has a label and an icon, and none is a percentage", () => {
  for (const [key, meta] of Object.entries(STATUS_META)) {
    assert.ok(meta.label && meta.icon, key);
    assert.doesNotMatch(meta.label, /%/);
  }
  assert.deepEqual(FILTER_ORDER.slice(0, 4), ["all", "failing", "conflicting", "partial"]);
});

test("the navigator filters by status, stale overlay and text", () => {
  assert.deepEqual(filterControls(rows, "failing", "").map((r) => r.ref), ["PR.AA-03"]);
  assert.deepEqual(filterControls(rows, "stale", "").map((r) => r.ref), ["PR.AA-05"]);
  assert.deepEqual(filterControls(rows, "all", "policy").map((r) => r.ref), ["GV.PO-01"]);
  assert.deepEqual(filterControls(rows, "all", "pr.aa").map((r) => r.ref), ["PR.AA-03", "PR.AA-05"]);
  const counts = { failing: 4, partial: 6, no_evidence: 89, excepted: 0, satisfied: 7, stale: 2 };
  assert.equal(filterCount(counts, "all"), 106);
  assert.equal(filterCount(counts, "stale"), 2);
});

test("coverage is a count of checks", () => {
  assert.equal(checkCoverage(0, 0), "No mapped checks");
  assert.equal(checkCoverage(1, 1), "1 mapped check");
  assert.equal(checkCoverage(28, 28), "28 mapped checks");
  assert.equal(checkCoverage(3, 1), "1 of 3 mapped checks have results");
});

test("exception expiry is the end of the chosen UTC day, at most 365 days out", () => {
  assert.equal(expiryFromDate("2026-12-31"), "2026-12-31T23:59:59.000Z");
  assert.equal(expiryFromDate("2026-02-30"), null);
  assert.equal(expiryFromDate("31/12/2026"), null);
  const now = new Date("2026-11-30T10:00:00Z");
  const form = { justification: "Scanner replacement (fictional).", ownerName: "IT lead (fictional)", expiresOn: "2026-12-31" };
  assert.equal(exceptionProblem(form, now), null);
  assert.match(exceptionProblem({ ...form, justification: " " }, now), /justification/);
  assert.match(exceptionProblem({ ...form, ownerName: "" }, now), /owns/);
  assert.match(exceptionProblem({ ...form, expiresOn: "" }, now), /expiry date/);
  assert.match(exceptionProblem({ ...form, expiresOn: "2026-11-29" }, now), /future/);
  assert.equal(exceptionProblem({ ...form, expiresOn: "2027-11-30" }, now), null);
  assert.match(exceptionProblem({ ...form, expiresOn: "2027-12-01" }, now), /365 days/);
});

test("ruling and evidence forms explain what is missing", () => {
  assert.equal(rulingProblem({ note: "Checked (fictional).", freshnessDays: 90 }), null);
  assert.match(rulingProblem({ note: "", freshnessDays: 90 }), /note/);
  assert.match(rulingProblem({ note: "x", freshnessDays: 0 }), /between 1 and 365/);
  assert.match(rulingProblem({ note: "x", freshnessDays: 1.5 }), /between 1 and 365/);
  assert.equal(evidenceProblem("Policy", { name: "policy.PDF", size: 10 }), null);
  assert.match(evidenceProblem("", { name: "a.pdf", size: 1 }), /title/);
  assert.match(evidenceProblem("x", null), /Choose/);
  assert.match(evidenceProblem("x", { name: "a.docx", size: 1 }), /PDF documents and PNG/);
  assert.match(evidenceProblem("x", { name: "a.png", size: 0 }), /empty/);
  assert.match(evidenceProblem("x", { name: "a.png", size: 21 * 1024 * 1024 }), /20 MB/);
});

test("ruling, exception and document ledger entries read plainly", () => {
  assert.equal(linkedSummary("ruling.recorded", { controlRef: "PR.AA-03", decision: "not_applicable" }), "Ruling on PR.AA-03: not applicable");
  assert.equal(
    linkedSummary("exception.created", { controlRef: "MS.AAD.1.1v1", expiresAt: "2026-11-21T00:00:00+00:00" }),
    "Exception for MS.AAD.1.1v1 until 2026-11-21",
  );
  assert.equal(linkedSummary("document.added", { title: "Policy v3", controlRef: "GV.PO-01" }), "Policy v3 attached to GV.PO-01");
});

test("dockets sit in the Evidence group before the ledger", () => {
  assert.equal(activeDestination("/dockets"), "dockets");
  assert.equal(activeDestination("/drift"), "drift");
  assert.equal(activeDestination("/conditional-access"), "ca");
  assert.deepEqual(navigationGroups[0].items, ["overview", "portfolio", "import", "runs", "dockets", "ca", "posture", "drift", "witnesses", "ledger", "writs", "requests", "documents", "policy"]);
});

test("asOf reads a past day or time and ignores the future and nonsense", () => {
  const now = new Date("2026-11-30T09:00:00Z");
  assert.equal(asOf("2026-10-01", now), "2026-10-01T23:59:59Z");
  assert.equal(asOf("2026-10-01T10:00:00Z", now), "2026-10-01T10:00:00Z");
  assert.equal(asOf("2026-11-30", now), null);
  assert.equal(asOf("2027-01-01", now), null);
  assert.equal(asOf("2026-02-30", now), null);
  assert.equal(asOf("yesterday", now), null);
  assert.equal(asOf(null, now), null);
});
