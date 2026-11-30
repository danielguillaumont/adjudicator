/** Pure helpers for identity snapshots (no React, no fetch). */

export type PrincipalKind = "member" | "guest" | "service_principal" | "group";
export type AssignmentType = "active" | "eligible" | "member" | "owner" | "app_permission" | "delegated_grant";

export type SnapshotCounts = {
  members: number;
  guests: number;
  servicePrincipals: number;
  groups: number;
  grants: number;
  privilegedGrants: number;
  globalAdmins: number;
  unresolved: number;
};

export type Principal = {
  key: string;
  kind: PrincipalKind;
  label: string;
  enabled: boolean | null;
  createdAt: string | null;
  lastSignIn: string | null;
  signInUnknownReason: string | null;
  homeDomain: string | null;
};

export type AppSummary = Principal & {
  registeredHere: boolean;
  ownerCount: number;
  permissions: { name: string; type: "app_permission" | "delegated_grant"; privileged: boolean; scope: string }[];
  credentialExpiringSoon: string | null;
  credentialExpired: boolean;
};

export const KIND_LABELS: Record<PrincipalKind, string> = {
  member: "Member",
  guest: "Guest",
  service_principal: "App",
  group: "Group",
};

export const ASSIGNMENT_LABELS: Record<AssignmentType, string> = {
  active: "Active role",
  eligible: "Eligible role (PIM)",
  member: "Member",
  owner: "Owner",
  app_permission: "App permission",
  delegated_grant: "Delegated permission",
};

/** Plain names for the data a licence or permission didn't provide. */
export const UNKNOWN_LABELS: Record<string, string> = {
  signInActivity: "Sign-in activity",
  pim: "PIM eligibility",
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DAY_MS = 86_400_000;

export function dayLabel(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Unknown date";
  return `${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]} ${date.getUTCFullYear()}`;
}

function plural(n: number, word: string, many = `${word}s`): string {
  return `${n} ${n === 1 ? word : many}`;
}

/** "57 members · 20 guests · 25 groups · 14 apps · 266 grants, 25 privileged" */
export function countsLine(c: SnapshotCounts): string {
  return [
    plural(c.members, "member"),
    plural(c.guests, "guest"),
    plural(c.groups, "group"),
    plural(c.servicePrincipals, "app"),
    `${plural(c.grants, "grant")}, ${c.privilegedGrants} privileged`,
  ].join(" · ");
}

/** What we know about a person's last sign-in, never guessing "never". */
export function signInText(p: Pick<Principal, "kind" | "lastSignIn" | "signInUnknownReason">, takenAt: string): string | null {
  if (p.kind !== "member" && p.kind !== "guest") return null;
  if (p.lastSignIn) {
    const days = Math.floor((new Date(takenAt).getTime() - new Date(p.lastSignIn).getTime()) / DAY_MS);
    if (days <= 0) return "Signed in that day";
    return `Last sign-in ${plural(days, "day")} before the snapshot`;
  }
  if (p.signInUnknownReason?.startsWith("No sign-in recorded")) return p.signInUnknownReason;
  return p.signInUnknownReason ? `Sign-in unknown: ${p.signInUnknownReason}` : "Sign-in unknown";
}

/** Days since the last sign-in, or null when it isn't known. */
export function daysSinceSignIn(p: Pick<Principal, "lastSignIn">, takenAt: string): number | null {
  if (!p.lastSignIn) return null;
  return Math.floor((new Date(takenAt).getTime() - new Date(p.lastSignIn).getTime()) / DAY_MS);
}

export function credentialText(app: Pick<AppSummary, "credentialExpiringSoon" | "credentialExpired">, takenAt: string): string | null {
  if (app.credentialExpiringSoon) {
    const days = Math.ceil((new Date(app.credentialExpiringSoon).getTime() - new Date(takenAt).getTime()) / DAY_MS);
    return `Credential expires ${dayLabel(app.credentialExpiringSoon)} (${plural(days, "day")} after the snapshot)`;
  }
  return app.credentialExpired ? "Has an expired credential" : null;
}

export function ownerText(app: Pick<AppSummary, "ownerCount" | "registeredHere">): string {
  if (!app.registeredHere) return "Registered elsewhere";
  return app.ownerCount === 0 ? "No owner" : plural(app.ownerCount, "owner");
}

/** "2 added · 1 removed", privileged first when there are any. */
export function diffLine(added: { resource: { privileged: boolean } }[], removed: { resource: { privileged: boolean } }[]): string {
  if (added.length === 0 && removed.length === 0) return "No access changed";
  const privileged = [...added, ...removed].filter((g) => g.resource.privileged).length;
  const base = `${added.length} added · ${removed.length} removed`;
  return privileged ? `${base} · ${privileged} privileged` : base;
}
