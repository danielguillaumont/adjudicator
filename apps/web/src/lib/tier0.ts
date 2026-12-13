import { API_PREFIX, apiJson } from "@/lib/api";

export type Tier0Step = { from: string; relation: string; to: string };

export type Tier0Path = {
  key: string;
  label: string;
  kind: "member" | "guest" | "group" | "service_principal";
  direct: boolean;
  reason: string;
  steps: Tier0Step[];
  sentence: string;
};

export type Tier0Report = { snapshotId: string; takenAt: string; holders: number; direct: number; paths: Tier0Path[] };

export function getTier0(snapshotId: string): Promise<Tier0Report> {
  return apiJson<Tier0Report>(`/identity/snapshots/${encodeURIComponent(snapshotId)}/tier0`);
}

export function tier0CsvHref(snapshotId: string): string {
  return `${API_PREFIX}/identity/snapshots/${encodeURIComponent(snapshotId)}/tier0?format=csv`;
}
