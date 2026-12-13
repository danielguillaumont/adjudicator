import test from "node:test";
import assert from "node:assert/strict";

import { attachmentName, defaultPeriod, periodDays, periodProblem, oscalPath, summaryPath } from "../src/lib/writs-format.ts";

const today = new Date("2026-11-30T15:00:00Z");

test("the default period is the 90 days ending today (UTC)", () => {
  const period = defaultPeriod(today);
  assert.deepEqual(period, { from: "2026-09-02", to: "2026-11-30" });
  assert.equal(periodDays(period.from, period.to), 90);
});

test("period problems match the API's, in plain words", () => {
  assert.equal(periodProblem("2026-09-01", "2026-11-29", today), null);
  assert.match(periodProblem("", "2026-11-29", today), /first day/);
  assert.match(periodProblem("2026-11-02", "2026-11-01", today), /starts after it ends/);
  assert.match(periodProblem("2026-11-01", "2026-12-01", today), /future/);
  assert.match(periodProblem("2025-01-01", "2026-11-01", today), /at most 400/);
  assert.match(periodProblem("2026-02-30", "2026-11-01", today), /first day/);
});

test("download names come only from a quoted, path-free filename", () => {
  assert.equal(attachmentName('attachment; filename="writ-a.zip"'), "writ-a.zip");
  assert.equal(attachmentName('attachment; filename="../evil.zip"'), "writ.zip");
  assert.equal(attachmentName(null), "writ.zip");
});

test("the preview path carries the chosen settings", () => {
  assert.equal(
    summaryPath({ framework: "nist-csf-2", from: "2026-09-01", to: "2026-11-29" }),
    "/api/writs/summary?framework=nist-csf-2&from=2026-09-01&to=2026-11-29",
  );
});

test("the OSCAL paths carry the settings and the model", () => {
  assert.equal(
    oscalPath("poam", { framework: "cisa-scuba", from: "2026-09-01", to: "2026-11-15", tenantId: "t1" }),
    "/api/writs/oscal?framework=cisa-scuba&from=2026-09-01&to=2026-11-15&kind=poam&tenantId=t1",
  );
});
