import test from "node:test";
import assert from "node:assert/strict";

import { linkedHref, linkedSummary } from "../src/lib/ledger-format.ts";
import { ageText, changeCountLine, collectionLine, postureLine } from "../src/lib/overview-format.ts";

test("age of the latest evidence reads plainly", () => {
  const at = "2026-11-30T12:00:00Z";
  assert.equal(ageText(null, at), "Never");
  assert.equal(ageText("2026-11-30T11:30:00Z", at), "Less than an hour ago");
  assert.equal(ageText("2026-11-30T11:00:00Z", at), "1 hour ago");
  assert.equal(ageText("2026-11-29T06:00:00Z", at), "30 hours ago");
  assert.equal(ageText("2026-11-20T12:00:00Z", at), "10 days ago");
  assert.equal(ageText("2026-12-01T12:00:00Z", at), "In the future");
});

test("collection coverage is counted days, with unknown days named", () => {
  assert.equal(collectionLine(30, 30), "Ran on 30 of the last 30 days.");
  assert.equal(collectionLine(25, 30), "Ran on 25 of the last 30 days; 5 days unknown.");
  assert.equal(collectionLine(29, 30), "Ran on 29 of the last 30 days; 1 day unknown.");
});

test("posture is a sentence of counts, never a score", () => {
  assert.equal(postureLine({ failing: 4, partial: 6, stale: 0, satisfied: 7 }), "4 failing, 6 partial");
  assert.equal(postureLine({ failing: 1, no_evidence: 89, satisfied: 7 }), "1 failing, 89 without evidence");
  assert.equal(postureLine({ no_evidence: 144 }), "144 without evidence");
  assert.equal(postureLine({ satisfied: 7 }), "Nothing failing, partial or stale");
  assert.doesNotMatch(postureLine({ failing: 1, stale: 2 }), /%|score/i);
});

test("run diff summary lists change kinds in order", () => {
  assert.equal(changeCountLine({ new_pass: 2, new_fail: 1 }, 20), "1 new failure · 2 now passing · 20 unchanged");
  assert.equal(changeCountLine({}, 25), "No changes · 25 unchanged");
  assert.equal(changeCountLine({ changed: 1, new_check: 3 }, 24), "1 other change · 3 new checks · 24 unchanged");
});

test("ledger entries link to what they are about", () => {
  assert.equal(linkedHref("run.imported", { runId: "abc" }), "/runs?run=abc");
  assert.equal(
    linkedHref("exception.created", { framework: "cisa-scuba", controlRef: "MS.AAD.1.1v1" }),
    "/dockets?framework=cisa-scuba&control=MS.AAD.1.1v1",
  );
  assert.equal(linkedHref("mapping.decided", {}), "/frameworks");
  assert.equal(linkedHref("tenant.created", {}), null);
  assert.equal(linkedHref("ruling.recorded", { framework: "nist-csf-2" }), null);
});

test("writ exports are summarised and link to the Writs screen", () => {
  assert.equal(
    linkedSummary("writ.exported", { framework: "nist-csf-2", periodFrom: "2026-09-01", periodTo: "2026-11-29" }),
    "Writ for nist-csf-2, 2026-09-01 to 2026-11-29",
  );
  assert.equal(linkedSummary("writ.exported", { framework: "cis-m365", includesRaw: true }), "Writ for cis-m365, with raw output");
  assert.equal(linkedHref("writ.exported", {}), "/writs");
});
