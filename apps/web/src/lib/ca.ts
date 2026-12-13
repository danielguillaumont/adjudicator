import { apiJson } from "@/lib/api";

export type CaSnapshot = { id: string; takenAt: string; policyCount: number; missing: string[] };
export type CaPolicy = { id: string; name: string; state: string; stateLabel: string; text: string; modified: string | null };
export type CaChange = { at: string; snapshotId: string; kind: "added" | "removed" | "changed"; policy: string; lines: string[] };
export type CaOverview = {
  tenant: { id: string; displayName: string } | null;
  snapshots: CaSnapshot[];
  current: CaSnapshot | null;
  policies: CaPolicy[];
  changes: CaChange[];
};

export function getCa(snapshotId?: string): Promise<CaOverview> {
  return apiJson<CaOverview>(snapshotId ? `/ca?snapshotId=${encodeURIComponent(snapshotId)}` : "/ca");
}
