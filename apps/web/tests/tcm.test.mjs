import assert from "node:assert/strict";
import { test } from "node:test";

import { daysBetween, durationText, propertyLine, resourceTypeLabel } from "../src/lib/tcm-format.ts";

test("property lines name the current and desired values", () => {
  assert.equal(
    propertyLine({ propertyName: "State", currentValue: "Disabled", desiredValue: "Enabled" }),
    "State is Disabled, expected Enabled.",
  );
  assert.equal(propertyLine({ propertyName: "ExcludeGroups", currentValue: ["a", "b"], desiredValue: [] }), "ExcludeGroups is a, b, expected (empty).");
  assert.equal(propertyLine({ propertyName: "Mode", currentValue: "x" }), "Mode is x.");
  assert.equal(propertyLine({}), "A property is (empty).");
});

test("resource types read as workload and name", () => {
  assert.equal(resourceTypeLabel("microsoft.entra.conditionalaccesspolicy"), "Entra · conditionalaccesspolicy");
  assert.equal(resourceTypeLabel("microsoft.aad.conditionalaccesspolicy"), "Entra · conditionalaccesspolicy");
  assert.equal(resourceTypeLabel("microsoft.exchange.accepteddomain"), "Exchange · accepteddomain");
  assert.equal(resourceTypeLabel("custom"), "custom");
});

test("durations are whole days and never negative", () => {
  assert.equal(daysBetween("2026-10-02T06:30:00Z", "2026-10-04T06:30:00Z"), 2);
  assert.equal(daysBetween("2026-10-04T00:00:00Z", "2026-10-02T00:00:00Z"), 0);
  assert.equal(durationText("2026-10-02T06:30:00Z", "2026-10-04T06:30:00Z", "fixed"), "2 days");
  assert.equal(durationText("2026-10-02T06:30:00Z", null, "active"), "still active");
  assert.equal(durationText("2026-10-02T06:30:00Z", "2026-10-02T09:00:00Z", "gone"), "less than a day");
});
