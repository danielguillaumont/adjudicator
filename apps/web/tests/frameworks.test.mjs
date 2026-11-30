import test from "node:test";
import assert from "node:assert/strict";

import { coverageLine, sortForReview, suggestionBlocker, textNote } from "../src/lib/frameworks-format.ts";
import { linkedSummary } from "../src/lib/ledger-format.ts";
import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";

test("text notes say plainly what ships for each framework", () => {
  assert.equal(textNote({ textIncluded: true, ownerTextCount: 0 }), "Full control text included.");
  assert.match(textNote({ textIncluded: false, ownerTextCount: 0 }), /IDs and short titles only.*adj catalog import-text/);
  assert.match(textNote({ textIncluded: false, ownerTextCount: 3 }), /attached to 3 controls on this machine/);
});

test("coverage is a count, never a percentage", () => {
  const line = coverageLine({ mappedControlCount: 84, controlCount: 106 });
  assert.equal(line, "84 of 106 controls have an approved mapping");
  assert.doesNotMatch(line, /%/);
});

test("pending suggestions sort first, newest first within a group", () => {
  const rows = [
    { id: "a", status: "approved", createdAt: "2026-11-02" },
    { id: "b", status: "pending", createdAt: "2026-11-01" },
    { id: "c", status: "pending", createdAt: "2026-11-03" },
  ];
  assert.deepEqual(sortForReview(rows).map((r) => r.id), ["c", "b", "a"]);
});

test("the suggestion button explains exactly what is missing", () => {
  const nist = { aiAvailable: true, name: "NIST Cybersecurity Framework" };
  const iso = { aiAvailable: false, name: "ISO/IEC 27001:2022 Annex A" };
  const ready = { aiEnabled: true, checkRef: "maester:MT.1007", framework: nist, consent: true };
  assert.equal(suggestionBlocker(ready), null);
  assert.match(suggestionBlocker({ ...ready, aiEnabled: false }), /ADJ_AI_PROVIDER/);
  assert.equal(suggestionBlocker({ ...ready, checkRef: " " }), "Choose a check first.");
  assert.match(suggestionBlocker({ ...ready, framework: iso }), /ships IDs only/);
  assert.match(suggestionBlocker({ ...ready, consent: false }), /consent/);
});

test("mapping and catalog ledger entries get readable summaries", () => {
  assert.equal(
    linkedSummary("mapping.decided", {
      decision: "approve",
      checkRef: "maester:MT.1007",
      framework: "nist-csf-2",
      controlRef: "PR.AA-03",
    }),
    "Approved maester:MT.1007 → nist-csf-2 PR.AA-03",
  );
  assert.match(linkedSummary("mapping.decided", { decision: "reject" }), /^Rejected check → control$/);
  assert.equal(
    linkedSummary("catalog.synced", { catalogs: [{}, {}, {}, {}, {}], changes: { mappingsAdded: 387 } }),
    "5 framework catalogs, 387 curated mappings added",
  );
});

test("frameworks sit in the Setup group", () => {
  assert.equal(activeDestination("/frameworks"), "frameworks");
  assert.match(destinations.frameworks.description, /mappings/);
  assert.deepEqual(navigationGroups.find((g) => g.label === "Setup")?.items, ["frameworks"]);
});
