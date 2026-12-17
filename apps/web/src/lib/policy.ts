import { apiJson } from "@/lib/api";

export type PolicyCommit = { sha: string; author: string; committedAt: string; subject: string };
export type PolicySync = {
  id: string;
  syncedAt: string;
  commit: string;
  author: string;
  committedAt: string;
  changes: string[];
  commits: PolicyCommit[];
};
export type PolicyOverview = {
  tenant: { id: string; displayName: string } | null;
  managed: boolean;
  syncs: PolicySync[];
  drift: string[];
};

export function getPolicy(): Promise<PolicyOverview> {
  return apiJson<PolicyOverview>("/policy");
}
