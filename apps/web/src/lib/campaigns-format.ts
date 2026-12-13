/** Pure helpers for access review campaigns (Excommunicado). No React, no fetch. */

export type ItemGroup = "privileged_roles" | "other_roles" | "guests" | "app_permissions" | "groups";
export type Decision = "keep" | "revoke" | "needs_info";
export type CampaignStatus = "open" | "overdue" | "completed";
export type Suggestion = "revoke" | "review" | "keep";
export type ItemReviewStatus = "current" | "stale" | "removed";
export type CoverageStatus = "unreviewed" | "current" | "stale";
export type Tone = "success" | "warning" | "danger" | "info" | "neutral";

export type Progress = { keep: number; revoke: number; needsInfo: number; undecided: number };

export type Recommendation = { code: string; message: string; suggestion: Suggestion };

export const GROUP_ORDER: ItemGroup[] = ["privileged_roles", "other_roles", "guests", "app_permissions", "groups"];

export const GROUP_LABELS: Record<ItemGroup, string> = {
  privileged_roles: "Privileged roles",
  other_roles: "Other directory roles",
  guests: "Guests",
  app_permissions: "App permissions",
  groups: "Group memberships",
};

export const GROUP_HINTS: Record<ItemGroup, string> = {
  privileged_roles: "Global Administrator and other roles Microsoft labels privileged.",
  other_roles: "Every other directory role assignment.",
  guests: "Everything guests from other organisations hold.",
  app_permissions: "Microsoft Graph permissions granted to apps.",
  groups: "Members and owners of the groups you choose.",
};

export const DEFAULT_REVIEWERS: Record<ItemGroup, string> = {
  privileged_roles: "IT lead",
  other_roles: "IT lead",
  guests: "Practice manager",
  app_permissions: "App owner",
  groups: "Group owner",
};

export const DECISION_LABELS: Record<Decision, string> = { keep: "Keep", revoke: "Revoke", needs_info: "Needs info" };

export const DECISION_TONES: Record<Decision, Tone> = { keep: "success", revoke: "danger", needs_info: "warning" };

export const SUGGESTION_LABELS: Record<Suggestion, string> = {
  revoke: "Suggests revoke",
  review: "Worth a closer look",
  keep: "Suggests keep",
};

export const SUGGESTION_TONES: Record<Suggestion, Tone> = { revoke: "danger", review: "warning", keep: "info" };

export const CAMPAIGN_STATUS_META: Record<CampaignStatus, { label: string; tone: Tone }> = {
  open: { label: "Open", tone: "info" },
  overdue: { label: "Overdue", tone: "warning" },
  completed: { label: "Completed", tone: "success" },
};

export const ITEM_REVIEW_STATUS: Record<ItemReviewStatus, { label: string; hint: string; tone: Tone }> = {
  current: { label: "Unchanged", hint: "The latest snapshot still shows this access as reviewed.", tone: "neutral" },
  stale: { label: "Changed since", hint: "The access or the account changed after this review froze it.", tone: "warning" },
  removed: { label: "Gone", hint: "The latest snapshot no longer shows this access.", tone: "info" },
};

export const COVERAGE_META: Record<CoverageStatus, { label: string; tone: Tone }> = {
  unreviewed: { label: "Unreviewed", tone: "warning" },
  current: { label: "Current", tone: "success" },
  stale: { label: "Stale", tone: "warning" },
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86_400_000;

export function day(iso: string | null | undefined): string {
  if (!iso) return "Unknown date";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Unknown date";
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
}

function plural(n: number, word: string, many = `${word}s`): string {
  return `${n} ${n === 1 ? word : many}`;
}

export function decidedCount(p: Progress): number {
  return p.keep + p.revoke + p.needsInfo;
}

/** "41 of 62 decided · 7 revoke · 1 needs info". Counts only, never a percentage. */
export function progressLine(p: Progress): string {
  const total = decidedCount(p) + p.undecided;
  const parts = [`${p.keep + p.revoke} of ${total} decided`];
  if (p.revoke) parts.push(`${p.revoke} revoke`);
  if (p.needsInfo) parts.push(`${p.needsInfo} need${p.needsInfo === 1 ? "s" : ""} info`);
  return parts.join(" · ");
}

/** What still stands between a campaign and completion, or null when it can be completed. */
export function completionBlocker(p: Progress): string | null {
  const waiting = p.undecided + p.needsInfo;
  if (waiting === 0) return null;
  return `${plural(waiting, "item")} still need${waiting === 1 ? "s" : ""} a keep or revoke decision.`;
}

export function dueText(status: CampaignStatus, dueAt: string, completedAt: string | null, now: Date = new Date()): string {
  if (status === "completed") return `Completed ${day(completedAt)}`;
  if (status === "overdue") return `Overdue since ${day(dueAt)}`;
  const days = Math.ceil((new Date(dueAt).getTime() - now.getTime()) / DAY_MS);
  if (days <= 1) return `Due ${day(dueAt)} (tomorrow or sooner)`;
  return `Due ${day(dueAt)} (${plural(days, "day")})`;
}

/** Mirrors the API's rule so the reviewer learns before saving. */
export function justificationProblem(decision: Decision, privileged: boolean, justification: string): string | null {
  const text = justification.trim();
  if (decision === "revoke" && !text) return "A justification is required for every revocation.";
  if (decision === "keep" && privileged && !text) return "A justification is required for keeping privileged access.";
  return null;
}

/** K, R and N record a decision; ignored while typing or with a modifier key held. */
export function shortcutDecision(event: {
  key: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  target?: { tagName?: string; isContentEditable?: boolean } | null;
}): Decision | null {
  if (event.ctrlKey || event.metaKey || event.altKey) return null;
  const tag = event.target?.tagName?.toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || event.target?.isContentEditable) return null;
  const key = event.key.toLowerCase();
  if (key === "k") return "keep";
  if (key === "r") return "revoke";
  if (key === "n") return "needs_info";
  return null;
}

/** The next item without a final decision after ``from``, wrapping around; null when none is left. */
export function nextUndecided<T extends { id: string; decision: Decision | null }>(items: T[], from: string | null): string | null {
  const start = Math.max(0, items.findIndex((item) => item.id === from));
  for (let step = 1; step <= items.length; step += 1) {
    const item = items[(start + step) % items.length];
    if (item.decision === null || item.decision === "needs_info") return item.id;
  }
  return null;
}

export type ItemFilter = "all" | "undecided" | "suggested" | "privileged" | Decision;

export const ITEM_FILTERS: { key: ItemFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "undecided", label: "Undecided" },
  { key: "suggested", label: "Flagged by a rule" },
  { key: "privileged", label: "Privileged" },
  { key: "revoke", label: "Revoke" },
  { key: "needs_info", label: "Needs info" },
];

type FilterableItem = {
  decision: Decision | null;
  recommendations: Recommendation[];
  resource: { name: string; privileged: boolean };
  principal: { label: string };
};

export function matchesItem(item: FilterableItem, filter: ItemFilter, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (q && !`${item.principal.label} ${item.resource.name}`.toLowerCase().includes(q)) return false;
  if (filter === "all") return true;
  if (filter === "undecided") return item.decision === null;
  if (filter === "suggested") return item.recommendations.some((r) => r.suggestion !== "keep");
  if (filter === "privileged") return item.resource.privileged;
  return item.decision === filter;
}

/** The strongest suggestion among an item's recommendations. */
export function topSuggestion(recommendations: Recommendation[]): Suggestion | null {
  for (const s of ["revoke", "review", "keep"] as const) {
    if (recommendations.some((r) => r.suggestion === s)) return s;
  }
  return null;
}

export type RiskLevel = "high" | "elevated" | "routine";
export type ItemRisk = { level: RiskLevel; points: number; reasons: { code: string; points: number; text: string }[] };

export const RISK_LABELS: Record<RiskLevel, string> = { high: "High risk", elevated: "Elevated", routine: "Routine" };
export const RISK_TONES: Record<RiskLevel, "danger" | "warning" | "neutral"> = { high: "danger", elevated: "warning", routine: "neutral" };

/** "High risk · 7 points" plus each reason with its points; nothing for items frozen before v4. */
export function riskSummary(risk: ItemRisk | undefined): { label: string; reasons: string[] } | null {
  if (!risk || !(risk.level in RISK_LABELS)) return null;
  const reasons = risk.reasons.map((r) => (r.points > 0 ? `${r.text} (+${r.points})` : r.text));
  return { label: `${RISK_LABELS[risk.level]} · ${risk.points} ${risk.points === 1 ? "point" : "points"}`, reasons };
}

export type ItemFacts = {
  risk?: ItemRisk;
  enabled?: boolean | null;
  lastSignIn?: string | null;
  signInUnknownReason?: string | null;
  homeDomain?: string | null;
  breakGlass?: boolean;
  takenAt?: string;
  registeredHere?: boolean;
  ownerCount?: number;
  credentialExpiringSoon?: string | null;
  assignmentExpires?: string;
};

/** Plain facts about the account behind an item, frozen with the campaign. Unknown stays unknown. */
export function factLines(kind: string, facts: ItemFacts): string[] {
  const out: string[] = [];
  if (facts.breakGlass) out.push("Marked as a break-glass account.");
  if (facts.enabled === false) out.push("The account is disabled.");
  if (kind === "member" || kind === "guest") {
    if (facts.lastSignIn && facts.takenAt) {
      const days = Math.floor((new Date(facts.takenAt).getTime() - new Date(facts.lastSignIn).getTime()) / DAY_MS);
      out.push(days <= 0 ? "Signed in on the day of the snapshot." : `Last signed in ${day(facts.lastSignIn)}, ${plural(days, "day")} before the snapshot.`);
    } else if (facts.signInUnknownReason) {
      out.push(facts.signInUnknownReason.startsWith("No sign-in recorded") ? facts.signInUnknownReason : `Sign-in unknown: ${facts.signInUnknownReason}`);
    } else {
      out.push("Sign-in unknown.");
    }
  }
  if (kind === "guest" && facts.homeDomain) out.push(`Home organisation: ${facts.homeDomain}.`);
  if (kind === "service_principal") {
    if (facts.registeredHere) {
      out.push(facts.ownerCount ? `Registered in this tenant, ${plural(facts.ownerCount, "owner")}.` : "Registered in this tenant, with no owner.");
    } else {
      out.push("Registered by another organisation.");
    }
    if (facts.credentialExpiringSoon) out.push(`A credential expires ${day(facts.credentialExpiringSoon)}.`);
  }
  if (facts.assignmentExpires) out.push(`The assignment ends ${day(facts.assignmentExpires)}.`);
  return out;
}

export type CampaignForm = {
  name: string;
  groups: ItemGroup[];
  groupKeys: string[];
  due: string; // yyyy-mm-dd
};

/** The end of the chosen due day in UTC, as an ISO string, or null for an invalid date. */
export function dueFromDate(value: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const date = new Date(`${value}T23:59:59Z`);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

export function campaignFormProblem(form: CampaignForm, now: Date = new Date()): string | null {
  if (!form.name.trim()) return "Give the access review a name, such as “Q4 privileged access”.";
  if (form.groups.length === 0) return "Choose at least one kind of access to review.";
  if (form.groups.includes("groups") && form.groupKeys.length === 0) return "Choose at least one group, or untick Group memberships.";
  const due = dueFromDate(form.due);
  if (!due) return "Choose a due date.";
  if (new Date(due).getTime() <= now.getTime()) return "The due date must be in the future.";
  return null;
}

/** A due date two weeks out, as yyyy-mm-dd, for the form's default. */
export function defaultDue(now: Date = new Date()): string {
  return new Date(now.getTime() + 14 * DAY_MS).toISOString().slice(0, 10);
}

/** Partner domains typed one per line or comma-separated. */
export function parseDomains(text: string): string[] {
  return [...new Set(text.split(/[\s,;]+/).map((d) => d.trim().toLowerCase().replace(/^@/, "").replace(/\.$/, "")).filter(Boolean))];
}

export function previewLine(byGroup: Record<string, number>, total: number, flagged: number): string {
  if (total === 0) return "Nothing in the latest snapshot matches this scope.";
  const parts = GROUP_ORDER.filter((g) => byGroup[g]).map((g) => `${byGroup[g]} ${GROUP_LABELS[g].toLowerCase()}`);
  return `${plural(total, "item")}: ${parts.join(", ")}. ${flagged} flagged by a rule.`;
}

// ------------------------------------------------ Excommunication (approved revocations)

export type RemediationState = "planned" | "executed" | "verified" | "not_observed" | "failed" | "blocked";
export type RemediationCounts = Record<"planned" | "executed" | "verified" | "notObserved" | "failed" | "blocked", number>;

export const REMEDIATION_STATE_META: Record<RemediationState, { label: string; hint: string; tone: Tone }> = {
  planned: {
    label: "Revoked (pending verification)",
    hint: "Approved for revocation. The next identity snapshot shows whether it's gone.",
    tone: "info",
  },
  executed: {
    label: "Revoked (pending verification)",
    hint: "Carried out by Adjudicator. The next identity snapshot confirms it.",
    tone: "info",
  },
  verified: { label: "Revoked (verified)", hint: "A later identity snapshot no longer shows this access.", tone: "success" },
  not_observed: {
    label: "Revocation not observed",
    hint: "A later identity snapshot still shows this access. Run the script, or remove it in Microsoft Entra.",
    tone: "warning",
  },
  failed: { label: "Failed", hint: "Removing it failed. Check it in the Microsoft Entra admin center.", tone: "danger" },
  blocked: { label: "Blocked", hint: "A guardrail stops Adjudicator from changing this.", tone: "neutral" },
};

/** "1 verified · 7 not observed", worst news first; "" when there is nothing to report. */
export function remediationLine(counts: RemediationCounts): string {
  const pending = counts.planned + counts.executed;
  const parts: string[] = [];
  if (counts.failed) parts.push(`${counts.failed} failed`);
  if (counts.notObserved) parts.push(`${counts.notObserved} not observed`);
  if (counts.blocked) parts.push(`${counts.blocked} blocked`);
  if (pending) parts.push(`${pending} pending verification`);
  if (counts.verified) parts.push(`${counts.verified} verified`);
  return parts.join(" · ");
}

/** The one line under a revocation: why it's blocked, what failed, or which snapshot settled it. */
export function remediationDetail(row: {
  state: RemediationState;
  blockedReason: string | null;
  error: string | null;
  checkedAt: string | null;
  action: string | null;
}): string {
  if (row.state === "blocked" && row.blockedReason) return row.blockedReason;
  if (row.state === "failed" && row.error) return row.error;
  if ((row.state === "verified" || row.state === "not_observed") && row.checkedAt) {
    return `Checked in the identity snapshot of ${day(row.checkedAt)}.`;
  }
  return row.action ? `${row.action}.` : "";
}

/** "12 decisions · 11 kept, 1 revoked · median 4.2 s apart" for one reviewer. */
export function qualityLine(q: {
  decisions: number;
  kept: number;
  revoked: number;
  inBulk: number;
  bySheet: number;
  medianMsBetweenDecisions: number | null;
}): string {
  const parts = [`${q.decisions} decision${q.decisions === 1 ? "" : "s"}`, `${q.kept} kept, ${q.revoked} revoked`];
  if (q.inBulk) parts.push(`${q.inBulk} in bulk`);
  if (q.bySheet) parts.push(`${q.bySheet} from a sheet`);
  if (q.medianMsBetweenDecisions !== null) parts.push(`median ${(q.medianMsBetweenDecisions / 1000).toFixed(1)} s apart`);
  return parts.join(" · ");
}
