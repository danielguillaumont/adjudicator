import { apiJson } from "@/lib/api";
import type { WorkloadLevel } from "@/lib/workloads-format";

export type WorkloadFinding = { code: string; level: WorkloadLevel; message: string };

export type Workload = {
  key: string;
  label: string;
  level: WorkloadLevel;
  tier: "tier0" | "high" | "standard" | "none";
  permissions: string[];
  findings: WorkloadFinding[];
  usage: string;
};

export type WorkloadList = {
  snapshotId: string;
  takenAt: string;
  counts: Record<WorkloadLevel, number>;
  workloads: Workload[];
};

export function getWorkloads(snapshotId: string): Promise<WorkloadList> {
  return apiJson<WorkloadList>(`/identity/snapshots/${encodeURIComponent(snapshotId)}/workloads`);
}
