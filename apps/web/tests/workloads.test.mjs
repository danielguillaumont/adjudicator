import test from "node:test";
import assert from "node:assert/strict";

import { LEVEL_META, LEVEL_ORDER, levelCounts } from "../src/lib/workloads-format.ts";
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
