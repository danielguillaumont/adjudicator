import test from "node:test";
import assert from "node:assert/strict";

import { REQUEST_META, countsLine, exportHref, uploadProblem } from "../src/lib/requests-format.ts";
import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";

test("request statuses always have text, an icon and a tone", () => {
  assert.deepEqual(Object.keys(REQUEST_META), ["provided", "partial", "missing"]);
  for (const meta of Object.values(REQUEST_META)) assert.ok(meta.label && meta.icon && meta.tone);
});

test("counts read plainly", () => {
  assert.equal(countsLine({ provided: 4, partial: 0, missing: 2 }), "4 provided · 2 missing");
  assert.equal(countsLine({ provided: 0, partial: 0, missing: 0 }), "No requests");
});

test("export links and upload checks", () => {
  assert.equal(exportHref("a b", "csv"), "/api/requests/a%20b/export?format=csv");
  assert.match(uploadProblem("", null), /title/);
  assert.match(uploadProblem("Audit", null), /Choose/);
  assert.match(uploadProblem("Audit", { name: "list.pdf", size: 1 }), /\.csv or \.xlsx/);
  assert.equal(uploadProblem("Audit", { name: "list.XLSX", size: 10 }), null);
});

test("Requests is an Evidence destination next to Writs", () => {
  assert.equal(destinations.requests.href, "/requests");
  const evidence = navigationGroups.find((g) => g.label === "Evidence");
  assert.ok(evidence && evidence.items.indexOf("requests") === evidence.items.indexOf("writs") + 1);
  assert.equal(activeDestination("/requests"), "requests");
});
