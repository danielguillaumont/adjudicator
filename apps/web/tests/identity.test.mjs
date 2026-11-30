import test from "node:test";
import assert from "node:assert/strict";

import {
  countsLine,
  credentialText,
  dayLabel,
  daysSinceSignIn,
  diffLine,
  ownerText,
  signInText,
} from "../src/lib/identity-format.ts";
import { linkedHref, linkedSummary } from "../src/lib/ledger-format.ts";
import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";

const TAKEN = "2026-11-27T05:30:00Z";

test("counts are plain numbers, never a percentage", () => {
  const line = countsLine({
    members: 57,
    guests: 20,
    groups: 25,
    servicePrincipals: 14,
    grants: 266,
    privilegedGrants: 25,
    globalAdmins: 7,
    unresolved: 0,
  });
  assert.equal(line, "57 members · 20 guests · 25 groups · 14 apps · 266 grants, 25 privileged");
  assert.doesNotMatch(line, /%/);
});

test("sign-in is measured, or unknown with its reason, never 'never'", () => {
  assert.equal(
    signInText({ kind: "member", lastSignIn: "2026-11-25T01:00:00Z", signInUnknownReason: null }, TAKEN),
    "Last sign-in 2 days before the snapshot",
  );
  assert.equal(signInText({ kind: "guest", lastSignIn: "2026-11-27T01:00:00Z", signInUnknownReason: null }, TAKEN), "Signed in that day");
  assert.equal(
    signInText({ kind: "guest", lastSignIn: null, signInUnknownReason: "No sign-in recorded by Microsoft Entra." }, TAKEN),
    "No sign-in recorded by Microsoft Entra.",
  );
  const unlicensed = signInText(
    { kind: "member", lastSignIn: null, signInUnknownReason: "Sign-in activity needs a Microsoft Entra ID P1 or P2 licence, and the tenant has none." },
    TAKEN,
  );
  assert.match(unlicensed, /^Sign-in unknown: Sign-in activity needs/);
  assert.equal(signInText({ kind: "member", lastSignIn: null, signInUnknownReason: null }, TAKEN), "Sign-in unknown");
  assert.equal(signInText({ kind: "group", lastSignIn: null, signInUnknownReason: null }, TAKEN), null);
  for (const text of [unlicensed]) assert.doesNotMatch(text, /never/i);
  assert.equal(daysSinceSignIn({ lastSignIn: null }, TAKEN), null);
  assert.equal(daysSinceSignIn({ lastSignIn: "2026-08-01T05:30:00Z" }, TAKEN), 118);
});

test("app credentials and owners", () => {
  assert.equal(
    credentialText({ credentialExpiringSoon: "2026-12-06T05:30:00Z", credentialExpired: false }, TAKEN),
    "Credential expires 6 Dec 2026 (9 days after the snapshot)",
  );
  assert.equal(credentialText({ credentialExpiringSoon: null, credentialExpired: true }, TAKEN), "Has an expired credential");
  assert.equal(credentialText({ credentialExpiringSoon: null, credentialExpired: false }, TAKEN), null);
  assert.equal(ownerText({ ownerCount: 0, registeredHere: true }), "No owner");
  assert.equal(ownerText({ ownerCount: 1, registeredHere: true }), "1 owner");
  assert.equal(ownerText({ ownerCount: 0, registeredHere: false }), "Registered elsewhere");
});

test("diff lines and dates", () => {
  const grant = (privileged) => ({ resource: { privileged } });
  assert.equal(diffLine([], []), "No access changed");
  assert.equal(diffLine([grant(true), grant(false)], [grant(false)]), "2 added · 1 removed · 1 privileged");
  assert.equal(diffLine([grant(false)], []), "1 added · 0 removed");
  assert.equal(dayLabel("2026-09-01T05:30:00Z"), "1 Sep 2026");
  assert.equal(dayLabel("nope"), "Unknown date");
});

test("access reviews have their own navigation group with a plain label", () => {
  const group = navigationGroups.find((g) => g.items.includes("snapshots"));
  assert.ok(group);
  assert.match(group.label, /Excommunicado/);
  assert.match(group.label, /Access reviews/);
  assert.equal(destinations.snapshots.href, "/access/snapshots");
  assert.equal(activeDestination("/access/snapshots"), "snapshots");
});

test("ledger rows for identity snapshots say what they hold and link to it", () => {
  const payload = { snapshotId: "abc", takenAt: "2026-11-27T05:30:00+00:00", completeness: "partial", counts: { grants: 266 } };
  assert.equal(linkedSummary("identity.snapshot", payload), "Identity snapshot from 2026-11-27 05:30 UTC, 266 grants (partial)");
  assert.equal(linkedHref("identity.snapshot", payload), "/access/snapshots?snapshot=abc");
  assert.equal(linkedSummary("identity.snapshot", {}), "Identity snapshot");
});
