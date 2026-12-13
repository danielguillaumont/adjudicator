import test from "node:test";
import assert from "node:assert/strict";

import { qualityLine, riskSummary,
  campaignFormProblem,
  completionBlocker,
  dueFromDate,
  dueText,
  factLines,
  justificationProblem,
  matchesItem,
  nextUndecided,
  parseDomains,
  previewLine,
  progressLine,
  REMEDIATION_STATE_META,
  remediationDetail,
  remediationLine,
  shortcutDecision,
  topSuggestion,
} from "../src/lib/campaigns-format.ts";
import { EVIDENCE_KIND_LABELS } from "../src/lib/dockets-format.ts";
import { linkedHref, linkedSummary } from "../src/lib/ledger-format.ts";
import { accessLine } from "../src/lib/overview-format.ts";
import { activeDestination, destinations, navigationGroups } from "../src/lib/primary-navigation.ts";

const NOW = new Date("2026-11-30T12:00:00Z");

test("progress is counts, never a percentage", () => {
  const line = progressLine({ keep: 30, revoke: 7, needsInfo: 1, undecided: 24 });
  assert.equal(line, "37 of 62 decided · 7 revoke · 1 needs info");
  assert.doesNotMatch(line, /%/);
  assert.equal(progressLine({ keep: 0, revoke: 0, needsInfo: 0, undecided: 3 }), "0 of 3 decided");
});

test("a review can be completed only when every item is kept or revoked", () => {
  assert.equal(completionBlocker({ keep: 1, revoke: 0, needsInfo: 1, undecided: 2 }), "3 items still need a keep or revoke decision.");
  assert.equal(completionBlocker({ keep: 1, revoke: 0, needsInfo: 0, undecided: 1 }), "1 item still needs a keep or revoke decision.");
  assert.equal(completionBlocker({ keep: 5, revoke: 2, needsInfo: 0, undecided: 0 }), null);
});

test("justifications match the API rules", () => {
  assert.equal(justificationProblem("revoke", false, " "), "A justification is required for every revocation.");
  assert.equal(justificationProblem("keep", true, ""), "A justification is required for keeping privileged access.");
  assert.equal(justificationProblem("keep", false, ""), null);
  assert.equal(justificationProblem("needs_info", true, ""), null);
  assert.equal(justificationProblem("revoke", true, "Left in June."), null);
});

test("K, R and N decide, except while typing or with a modifier", () => {
  assert.equal(shortcutDecision({ key: "k" }), "keep");
  assert.equal(shortcutDecision({ key: "R" }), "revoke");
  assert.equal(shortcutDecision({ key: "n", target: { tagName: "BUTTON" } }), "needs_info");
  assert.equal(shortcutDecision({ key: "k", target: { tagName: "TEXTAREA" } }), null);
  assert.equal(shortcutDecision({ key: "r", target: { tagName: "input" } }), null);
  assert.equal(shortcutDecision({ key: "r", ctrlKey: true }), null);
  assert.equal(shortcutDecision({ key: "x" }), null);
});

test("after a decision, the next undecided item is chosen, wrapping round", () => {
  const items = [
    { id: "a", decision: "keep" },
    { id: "b", decision: null },
    { id: "c", decision: "revoke" },
    { id: "d", decision: "needs_info" },
  ];
  assert.equal(nextUndecided(items, "a"), "b");
  assert.equal(nextUndecided(items, "b"), "d");
  assert.equal(nextUndecided(items, "d"), "b");
  assert.equal(nextUndecided([{ id: "a", decision: "keep" }], "a"), null);
});

test("filters and search", () => {
  const item = {
    decision: null,
    recommendations: [{ code: "guest_inactive", message: "x", suggestion: "revoke" }],
    resource: { name: "Partner - referrals", privileged: false },
    principal: { label: "user-0a1b2c3d4e5f" },
  };
  assert.ok(matchesItem(item, "undecided", ""));
  assert.ok(matchesItem(item, "suggested", "referrals"));
  assert.ok(!matchesItem(item, "privileged", ""));
  assert.ok(!matchesItem(item, "all", "global"));
  assert.ok(matchesItem({ ...item, decision: "revoke" }, "revoke", "USER-0A1B"));
  assert.equal(topSuggestion(item.recommendations), "revoke");
  assert.equal(topSuggestion([{ code: "break_glass", message: "", suggestion: "keep" }]), "keep");
  assert.equal(topSuggestion([]), null);
});

test("facts never guess at sign-in", () => {
  const taken = "2026-11-27T05:30:00Z";
  assert.deepEqual(factLines("guest", { enabled: true, lastSignIn: "2026-08-01T09:00:00Z", takenAt: taken, homeDomain: "partner.example" }), [
    "Last signed in 1 Aug 2026, 117 days before the snapshot.",
    "Home organisation: partner.example.",
  ]);
  assert.deepEqual(factLines("member", { enabled: false, signInUnknownReason: "Sign-in activity needs a Microsoft Entra ID P1 or P2 licence.", takenAt: taken }), [
    "The account is disabled.",
    "Sign-in unknown: Sign-in activity needs a Microsoft Entra ID P1 or P2 licence.",
  ]);
  assert.deepEqual(factLines("member", { takenAt: taken }), ["Sign-in unknown."]);
  assert.deepEqual(factLines("service_principal", { registeredHere: true, ownerCount: 0, credentialExpiringSoon: "2026-12-06T00:00:00Z" }), [
    "Registered in this tenant, with no owner.",
    "A credential expires 6 Dec 2026.",
  ]);
});

test("the new-review form explains what is missing", () => {
  const form = { name: "Q4", groups: ["privileged_roles"], groupKeys: [], due: "2026-12-14" };
  assert.equal(campaignFormProblem(form, NOW), null);
  assert.match(campaignFormProblem({ ...form, name: " " }, NOW), /Give the access review a name/);
  assert.equal(campaignFormProblem({ ...form, groups: [] }, NOW), "Choose at least one kind of access to review.");
  assert.equal(campaignFormProblem({ ...form, groups: ["groups"] }, NOW), "Choose at least one group, or untick Group memberships.");
  assert.equal(campaignFormProblem({ ...form, due: "2026-11-01" }, NOW), "The due date must be in the future.");
  assert.equal(campaignFormProblem({ ...form, due: "" }, NOW), "Choose a due date.");
  assert.equal(dueFromDate("2026-12-14"), "2026-12-14T23:59:59.000Z");
  assert.equal(dueFromDate("14/12/2026"), null);
});

test("due dates and the preview read plainly", () => {
  assert.equal(dueText("completed", "2026-10-31T23:59:59Z", "2026-10-20T16:00:00Z", NOW), "Completed 20 Oct 2026");
  assert.equal(dueText("overdue", "2026-11-01T23:59:59Z", null, NOW), "Overdue since 1 Nov 2026");
  assert.equal(dueText("open", "2026-12-14T23:59:59Z", null, NOW), "Due 14 Dec 2026 (15 days)");
  assert.equal(previewLine({ privileged_roles: 13, guests: 21 }, 34, 9), "34 items: 13 privileged roles, 21 guests. 9 flagged by a rule.");
  assert.equal(previewLine({}, 0, 0), "Nothing in the latest snapshot matches this scope.");
  assert.deepEqual(parseDomains("@Partner.example.\npartner.example, lab.example"), ["partner.example", "lab.example"]);
});

test("campaigns sit in the access reviews group with a plain description", () => {
  const group = navigationGroups.find((g) => g.items.includes("campaigns"));
  assert.ok(group && /Access reviews/.test(group.label));
  assert.equal(destinations.campaigns.href, "/access/campaigns");
  assert.match(destinations.campaigns.description, /Access reviews/);
  assert.equal(activeDestination("/access/campaigns/review"), "campaigns");
  assert.equal(activeDestination("/access/snapshots"), "snapshots");
});

test("ledger rows for access reviews say what happened and link to the review", () => {
  const id = "11111111-1111-4111-8111-111111111111";
  assert.equal(linkedSummary("campaign.created", { name: "Autumn access review", items: 62 }), "Access review “Autumn access review” started, 62 items");
  assert.equal(
    linkedSummary("review.decided", { decision: "revoke", principal: "user-0a1b2c3d4e5f", resource: "Global Administrator", via: "sheet" }),
    "Revoke: user-0a1b2c3d4e5f · Global Administrator (offline sheet)",
  );
  assert.equal(linkedSummary("campaign.sheet_imported", { decided: 1 }), "Reviewer sheet imported, 1 decision recorded");
  assert.equal(linkedSummary("campaign.completed", { name: "Autumn", counts: { revoke: 7 } }), "Access review “Autumn” completed, 7 to revoke");
  assert.equal(linkedHref("review.decided", { campaignId: id }), `/access/campaigns/review?campaign=${id}`);
  assert.equal(linkedHref("campaign.completed", {}), "/access/campaigns");
  assert.equal(linkedHref("access.settings_changed", {}), "/access/campaigns/settings");
});

test("an access review report reads as such in a docket", () => {
  assert.equal(EVIDENCE_KIND_LABELS.access_review, "Access review report (JSON)");
});

test("the overview access line", () => {
  assert.equal(accessLine({ stale: 1, snapshotTakenAt: "2026-11-27T05:30:00Z" }), "1 reviewed grant changed since · latest snapshot 27 Nov 2026");
});

test("revocation counts read worst news first and skip zeros", () => {
  const counts = { planned: 1, executed: 1, verified: 1, notObserved: 7, failed: 0, blocked: 2 };
  assert.equal(remediationLine(counts), "7 not observed · 2 blocked · 2 pending verification · 1 verified");
  assert.equal(remediationLine({ planned: 0, executed: 0, verified: 0, notObserved: 0, failed: 0, blocked: 0 }), "");
});

test("revocation states use the plain labels from the build plan", () => {
  assert.equal(REMEDIATION_STATE_META.planned.label, "Revoked (pending verification)");
  assert.equal(REMEDIATION_STATE_META.verified.label, "Revoked (verified)");
  assert.equal(REMEDIATION_STATE_META.not_observed.label, "Revocation not observed");
  assert.equal(REMEDIATION_STATE_META.blocked.tone, "neutral");
});

test("a revocation's detail line says why or when", () => {
  const base = { blockedReason: null, error: null, checkedAt: null, action: "Remove from the group" };
  assert.equal(remediationDetail({ ...base, state: "planned" }), "Remove from the group.");
  assert.equal(
    remediationDetail({ ...base, state: "blocked", blockedReason: "Break-glass account: Adjudicator never changes it." }),
    "Break-glass account: Adjudicator never changes it.",
  );
  assert.equal(
    remediationDetail({ ...base, state: "verified", checkedAt: "2026-11-27T05:30:00Z" }),
    "Checked in the identity snapshot of 27 Nov 2026.",
  );
  assert.equal(remediationDetail({ ...base, state: "failed", error: "Insufficient privileges (HTTP 403)" }), "Insufficient privileges (HTTP 403)");
});

test("revocation ledger entries are summarised and link to their review", () => {
  const payload = { campaignId: "c1", principal: "user-3f9a", resource: "Global Administrator" };
  assert.equal(linkedSummary("remediation.verified", payload), "Revocation verified: user-3f9a · Global Administrator");
  assert.equal(linkedSummary("remediation.not_observed", payload), "Revocation not observed: user-3f9a · Global Administrator");
  assert.equal(linkedSummary("remediation.planned", { items: [{}, {}] }), "2 revocations planned");
  assert.equal(linkedSummary("remediation.script_generated", { inScript: 7 }), "Revocation script downloaded, 7 revocations in it");
  assert.equal(linkedHref("remediation.executed", payload), "/access/campaigns/review?campaign=c1");
});

test("risk reads as a level with reasons, never a percentage", () => {
  const risk = {
    level: "high",
    points: 7,
    reasons: [
      { code: "tier0_role", points: 5, text: "Global Administrator is a tier-0 role." },
      { code: "standing_admin", points: 2, text: "Permanent assignment that could be eligible through PIM." },
      { code: "sign_in_unknown", points: 0, text: "Sign-in activity unknown, so not counted." },
    ],
  };
  const summary = riskSummary(risk);
  assert.equal(summary.label, "High risk · 7 points");
  assert.deepEqual(summary.reasons, [
    "Global Administrator is a tier-0 role. (+5)",
    "Permanent assignment that could be eligible through PIM. (+2)",
    "Sign-in activity unknown, so not counted.",
  ]);
  assert.ok(!summary.label.includes("%"));
  assert.equal(riskSummary(undefined), null);
  assert.equal(riskSummary({ level: "routine", points: 1, reasons: [] }).label, "Routine · 1 point");
});

test("delegation and reminders read plainly in the ledger", () => {
  assert.equal(linkedSummary("campaign.delegated", { items: 2, to: "Office lead" }), "2 review items delegated to Office lead");
  assert.equal(linkedSummary("campaign.reminded", { reviewers: { A: 1, B: 3 } }), "Reminder recorded for 2 reviewers with items waiting");
});

test("a reviewer's quality line names pace only when it's measured", () => {
  const base = { decisions: 30, kept: 29, revoked: 1, inBulk: 0, bySheet: 0, medianMsBetweenDecisions: 4200 };
  assert.equal(qualityLine(base), "30 decisions · 29 kept, 1 revoked · median 4.2 s apart");
  assert.equal(
    qualityLine({ ...base, inBulk: 12, bySheet: 3, medianMsBetweenDecisions: null }),
    "30 decisions · 29 kept, 1 revoked · 12 in bulk · 3 from a sheet",
  );
});
