import { apiJson } from "@/lib/api";
import type { AppSummary, AssignmentType, Principal, SnapshotCounts } from "@/lib/identity-format";
import type { Tenant } from "@/lib/runs";

export type SnapshotGap = { section: string; permission: string; reason: string };

export type SnapshotSummary = {
  id: string;
  tenantId: string;
  takenAt: string;
  completeness: "complete" | "partial";
  missing: SnapshotGap[];
  unknowns: Record<string, string>;
  counts: SnapshotCounts;
};

export type SnapshotList = { tenant: Tenant | null; snapshots: SnapshotSummary[] };

export type IdentityResource = {
  key: string;
  kind: "directory_role" | "group" | "app_role" | "oauth_scope";
  name: string;
  privileged: boolean;
};

export type IdentityGrant = {
  fingerprint: string;
  assignmentType: AssignmentType;
  scope: string;
  principal: Principal;
  resource: IdentityResource;
  attributes: Record<string, string | null>;
};

export type PrivilegedRole = {
  role: IdentityResource;
  holders: { assignmentType: AssignmentType; scope: string; principal: Principal }[];
};

export type SnapshotDetail = SnapshotSummary & {
  privilegedRoles: PrivilegedRole[];
  apps: AppSummary[];
  guestDomains: { domain: string; guests: number; disabled: number }[];
};

export type SnapshotDiff = {
  from: SnapshotSummary;
  to: SnapshotSummary;
  added: IdentityGrant[];
  removed: IdentityGrant[];
};

export function listSnapshots(): Promise<SnapshotList> {
  return apiJson<SnapshotList>("/identity/snapshots");
}

export function getSnapshot(id: string): Promise<SnapshotDetail> {
  return apiJson<SnapshotDetail>(`/identity/snapshots/${encodeURIComponent(id)}`);
}

export function diffSnapshots(from: string, to: string): Promise<SnapshotDiff> {
  const query = new URLSearchParams({ from, to });
  return apiJson<SnapshotDiff>(`/identity/diff?${query.toString()}`);
}
