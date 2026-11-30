import test from "node:test";
import assert from "node:assert/strict";

import { MAX_UPLOAD_BYTES, formatUtc, outcomeSummary, shortHash, uploadProblem } from "../src/lib/runs-format.ts";
import { bodyTooLarge } from "../src/lib/api-proxy.ts";
import { activeDestination } from "../src/lib/primary-navigation.ts";

test("outcome summaries list counts, attention first, never a percentage", () => {
  assert.equal(outcomeSummary({ pass: 40, fail: 3, warn: 2 }), "3 Fail · 2 Warning · 40 Pass");
  assert.equal(outcomeSummary({ not_applicable: 1, manual: 0 }), "1 N/A");
  assert.equal(outcomeSummary({}), "No results");
  assert.doesNotMatch(outcomeSummary({ pass: 1, fail: 1 }), /%/);
});

test("uploads are checked before sending, with specific reasons", () => {
  assert.equal(uploadProblem(null), "Choose a results file first.");
  assert.match(uploadProblem({ name: "a.json", size: 0 }), /is empty/);
  assert.match(uploadProblem({ name: "a.json", size: MAX_UPLOAD_BYTES + 1 }), /larger than 50 MB/);
  assert.match(uploadProblem({ name: "report.html", size: 10 }), /isn't a \.json file/);
  assert.equal(uploadProblem({ name: "ScubaResults_x.JSON", size: 10 }), null);
});

test("times are shown in UTC and hashes are shortened", () => {
  assert.equal(formatUtc("2026-09-01T06:04:11Z"), "2026-09-01 06:04 UTC");
  assert.equal(formatUtc("not a date"), "Unknown time");
  assert.equal(shortHash("a".repeat(64)), "aaaaaaaaaaaa");
});

test("the proxy refuses bodies over the upload cap", () => {
  assert.equal(bodyTooLarge(null), false);
  assert.equal(bodyTooLarge(String(10 * 1024 * 1024)), false);
  assert.equal(bodyTooLarge(String(60 * 1024 * 1024)), true);
});

test("the import screen is a navigation destination", () => {
  assert.equal(activeDestination("/import"), "import");
});
