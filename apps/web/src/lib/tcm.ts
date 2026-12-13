import { apiJson } from "@/lib/api";
import type { Tenant } from "@/lib/runs";
import type { DriftStatus, DriftedProperty } from "@/lib/tcm-format";

export type ConfigDrift = {
  id: string;
  driftUid: string;
  monitorUid: string;
  monitorName: string | null;
  resourceType: string;
  resourceNameRedacted: string;
  instanceRedacted: Record<string, unknown>;
  propertiesRedacted: DriftedProperty[];
  firstReportedAt: string | null;
  firstSeenAt: string;
  lastSeenAt: string;
  status: DriftStatus;
  resolvedAt: string | null;
  lastRunId: string;
};

export type TcmMonitor = {
  monitorUid: string;
  displayName: string;
  status: string;
  baselineFingerprint: string | null;
  baselineChangedAt: string | null;
  firstSeenAt: string;
  lastSeenAt: string;
};

export type ConfigDriftList = {
  tenant: Tenant | null;
  monitors: TcmMonitor[];
  drifts: ConfigDrift[];
  counts: Record<string, number>;
};

export function listDrifts(tenantId?: string | null): Promise<ConfigDriftList> {
  const query = tenantId ? `?tenantId=${encodeURIComponent(tenantId)}` : "";
  return apiJson<ConfigDriftList>(`/tcm/drifts${query}`);
}
