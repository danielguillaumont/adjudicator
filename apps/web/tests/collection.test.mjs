import test from "node:test";
import assert from "node:assert/strict";

import { collectorCommand, deliveryLine, pendingCount } from "../src/lib/alerts-format.ts";
import { csrfFromCookie, loginHref, safeNext } from "../src/lib/auth-format.ts";
import { linkedHref, linkedSummary } from "../src/lib/ledger-format.ts";
import { activeDestination, navigationGroups } from "../src/lib/primary-navigation.ts";

test("the CSRF token is read from its cookie only", () => {
  assert.equal(csrfFromCookie("theme=dark; adj_csrf=abc-123_x; other=1"), "abc-123_x");
  assert.equal(csrfFromCookie("adj_csrfx=nope; theme=dark"), null);
  assert.equal(csrfFromCookie(""), null);
});

test("after sign-in only local paths are followed, never another site", () => {
  assert.equal(safeNext("/access/campaigns?x=1"), "/access/campaigns?x=1");
  for (const bad of [null, "", "https://evil.example/", "//evil.example", "/\\evil.example", "/login?next=/x", "javascript:alert(1)"]) {
    assert.equal(safeNext(bad), "/", String(bad));
  }
  assert.equal(loginHref("/alerts"), "/login?next=%2Falerts");
  assert.equal(loginHref("/"), "/login");
});

test("a channel's last delivery reads as one plain line", () => {
  assert.equal(deliveryLine(null), "Nothing sent yet.");
  const at = "2026-11-30T09:05:00+00:00";
  assert.equal(deliveryLine({ attemptedAt: at, status: "sent", alertCount: 1, httpStatus: 200, error: null }), "Sent 1 alert 30 Nov 2026, 09:05 UTC.");
  assert.equal(deliveryLine({ attemptedAt: at, status: "sent", alertCount: 3, httpStatus: 200, error: null }), "Sent 3 alerts 30 Nov 2026, 09:05 UTC.");
  assert.match(
    deliveryLine({ attemptedAt: at, status: "failed", alertCount: 2, httpStatus: 500, error: "The webhook answered HTTP 500." }),
    /^Last attempt failed .*: The webhook answered HTTP 500\.$/,
  );
  assert.match(deliveryLine({ attemptedAt: at, status: "test", alertCount: 1, httpStatus: 200, error: null }), /^Test sent /);
});

test("the dry run counts what each channel would be sent", () => {
  const alerts = [{ pendingFor: ["a", "b"] }, { pendingFor: ["a"] }, { pendingFor: [] }];
  assert.equal(pendingCount(alerts, "a"), 2);
  assert.equal(pendingCount(alerts, "b"), 1);
  assert.equal(pendingCount(alerts, "c"), 0);
});

test("the collector command never contains a token", () => {
  const command = collectorCommand("http://127.0.0.1:3000");
  assert.match(command, /Invoke-AdjudicatorCollection\.ps1 -AdjudicatorUrl http:\/\/127\.0\.0\.1:3000 -Tool Maester -TokenPath/);
  assert.doesNotMatch(command, /adj_ingest_/);
  // Windows paths keep their backslashes.
  assert.ok(command.includes(String.raw`.\collectors\Invoke-AdjudicatorCollection.ps1`));
  assert.ok(command.includes(String.raw`"$env:USERPROFILE\.adjudicator\ingest-token.xml"`));
  assert.ok(command.includes(String.raw`New-Item -ItemType Directory -Force "$env:USERPROFILE\.adjudicator"`));
});

test("collection and alerts are Setup destinations", () => {
  const setup = navigationGroups.find((g) => g.label === "Setup");
  assert.deepEqual(setup?.items, ["frameworks", "collection", "alerts"]);
  assert.equal(activeDestination("/collection"), "collection");
  assert.equal(activeDestination("/alerts"), "alerts");
});

test("ledger rows for tokens, channels and the owner are summarised and linked", () => {
  assert.equal(linkedSummary("ingest_token.created", { name: "Nightly Maester" }), "Ingest token “Nightly Maester” created (upload runs only)");
  assert.equal(linkedSummary("ingest_token.revoked", { name: "Nightly Maester" }), "Ingest token “Nightly Maester” revoked");
  assert.equal(linkedSummary("alert_channel.created", { name: "IT", kind: "teams" }), "Alert channel “IT” added (Microsoft Teams)");
  assert.equal(linkedSummary("owner.password_set", { username: "owner", created: true }), "Owner account “owner” created");
  assert.equal(linkedSummary("owner.password_set", { username: "owner", created: false }), "Owner password changed for “owner”");
  assert.equal(linkedHref("ingest_token.created", {}), "/collection");
  assert.equal(linkedHref("alert_channel.removed", {}), "/alerts");
});
