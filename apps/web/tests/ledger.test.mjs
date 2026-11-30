import test from "node:test";
import assert from "node:assert/strict";

import { linkedArtifact, linkedSummary } from "../src/lib/ledger-format.ts";
import { activeDestination, destinations } from "../src/lib/primary-navigation.ts";

test("run entries summarise the tool, version, time and result count", () => {
  const payload = { tool: "maester", toolVersion: "2.1.0", executedAt: "2026-10-01T06:04:11+00:00", resultCount: 25 };
  assert.equal(linkedSummary("run.imported", payload), "Maester 2.1.0 run from 2026-10-01 06:04 UTC, 25 results");
  assert.equal(linkedSummary("run.imported", {}), "Tool run");
});

test("tenant entries show the tenant name; unknown types show nothing", () => {
  assert.equal(linkedSummary("tenant.created", { displayName: "Harbourline Dental Group (fictional)" }),
    "Harbourline Dental Group (fictional)");
  assert.equal(linkedSummary("future.type", { anything: 1 }), "");
});

test("only well-formed SHA-256 values are shown as linked files", () => {
  assert.equal(linkedArtifact({ artifactSha256: "a".repeat(64) }), "a".repeat(64));
  assert.equal(linkedArtifact({ artifactSha256: "<script>" }), null);
  assert.equal(linkedArtifact({}), null);
});

test("the ledger is a destination with its plain label", () => {
  assert.equal(activeDestination("/ledger"), "ledger");
  assert.match(destinations.ledger.description, /Evidence history/);
});
