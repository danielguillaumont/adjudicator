import test from "node:test";
import assert from "node:assert/strict";

import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";
import { PRODUCT_NAME, THEMED_TERMS, plainLabel } from "../src/lib/branding.ts";

test("Overview is active only at the root", () => {
  assert.equal(activeDestination("/"), "overview");
  assert.equal(activeDestination("/unknown"), null);
});

test("every destination appears in exactly one navigation group", () => {
  const grouped = navigationGroups.flatMap((group) => group.items);
  assert.deepEqual([...grouped].sort(), Object.keys(destinations).sort());
  assert.equal(new Set(grouped).size, grouped.length);
});

test("every destination has a plain description", () => {
  for (const item of Object.values(destinations)) assert.ok(item.description.length > 5, item.label);
});

test("branding exposes one product name and plain labels for every themed term", () => {
  assert.equal(PRODUCT_NAME, "Adjudicator");
  assert.deepEqual(Object.keys(THEMED_TERMS).sort(), [
    "Campaign", "Docket", "Excommunicado", "Excommunication", "Ledger", "Ruling", "Writ",
  ]);
  assert.equal(plainLabel("Writ"), "Evidence pack");
});
