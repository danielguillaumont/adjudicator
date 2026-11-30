import test from "node:test";
import assert from "node:assert/strict";

import { DAY_META, DAY_ORDER, rangesText, shortDay, statusRanges, timelinePeriod } from "../src/lib/timeline-format.ts";

const day = (d, status) => ({ day: d, status, reasons: [] });

test("timelinePeriod is the 90 days ending on the given day", () => {
  assert.deepEqual(timelinePeriod("2026-11-29"), { from: "2026-09-01", to: "2026-11-29" });
  assert.deepEqual(timelinePeriod("2026-03-01"), { from: "2025-12-02", to: "2026-03-01" });
});

test("statusRanges groups consecutive days", () => {
  const days = [
    day("2026-10-29", "failing"),
    day("2026-10-30", "unknown"),
    day("2026-10-31", "unknown"),
    day("2026-11-01", "failing"),
    day("2026-11-02", "unknown"),
  ];
  assert.deepEqual(statusRanges(days, "unknown"), [
    ["2026-10-30", "2026-10-31"],
    ["2026-11-02", "2026-11-02"],
  ]);
  assert.deepEqual(statusRanges(days, "satisfied"), []);
});

test("rangesText reads naturally and caps the list", () => {
  assert.equal(shortDay("2026-10-30"), "30 Oct");
  assert.equal(
    rangesText([
      ["2026-10-30", "2026-11-03"],
      ["2026-11-12", "2026-11-12"],
    ]),
    "30 Oct to 3 Nov; 12 Nov",
  );
  const many = Array.from({ length: 8 }, (_, i) => [`2026-09-0${i + 1}`, `2026-09-0${i + 1}`]);
  assert.match(rangesText(many), / and 2 more$/);
});

test("every day status has a label, and unknown never looks satisfied", () => {
  for (const s of DAY_ORDER) assert.ok(DAY_META[s].label);
  assert.equal(DAY_ORDER[0], "satisfied");
  assert.equal(DAY_ORDER.at(-1), "unknown");
  assert.notEqual(DAY_META.unknown.cell, DAY_META.satisfied.cell);
  assert.match(DAY_META.unknown.cell, /dashed/);
});
