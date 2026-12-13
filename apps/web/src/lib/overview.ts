import { apiJson } from "@/lib/api";
import type { ExceptionRow } from "@/lib/dockets";
import type { RulingDecision } from "@/lib/dockets-format";
import type { Tenant } from "@/lib/runs";
import type { Outcome } from "@/lib/runs-format";

export type FrameworkPosture = {
  key: string;
  name: string;
  textIncluded: boolean;
  controlCount: number;
  counts: Record<string, number>;
};

export type ToolPosture = {
  tool: "scubagear" | "maester" | "prowler" | "tcm" | "checks";
  latestRunId: string | null;
  latestExecutedAt: string | null;
  toolVersion: string | null;
  outcomeCounts: Partial<Record<Outcome, number>>;
  windowDays: number;
  daysCollected: number;
  daysUnknown: number;
};

export type DriftRow = {
  checkRef: string;
  title: string;
  tool: "scubagear" | "maester" | "prowler" | "tcm" | "checks";
  before: Outcome;
  after: Outcome;
  regression: boolean;
  runId: string;
  executedAt: string;
  previousExecutedAt: string;
};

export type StaleRulingRow = {
  framework: string;
  frameworkName: string;
  controlRef: string;
  controlTitle: string;
  decision: RulingDecision;
  reasons: string[];
};

export type Overview = {
  tenant: Tenant | null;
  tenants: Tenant[];
  at: string;
  windowDays: number;
  frameworks: FrameworkPosture[];
  tools: ToolPosture[];
  drift: DriftRow[];
  staleRulings: StaleRulingRow[];
  exceptions: ExceptionRow[];
  /** Excommunicado coverage; only present for the current moment and once there's a snapshot. */
  access?: AccessOverview | null;
};

export type AccessOverview = {
  summary: string;
  snapshotTakenAt: string | null;
  lastReview: { id: string; name: string; completedAt: string } | null;
  privilegedUnreviewed: number;
  stale: number;
  openCampaigns: number;
  overdueCampaigns: number;
};

export function getOverview(tenantId?: string): Promise<Overview> {
  const query = tenantId ? `?tenantId=${encodeURIComponent(tenantId)}` : "";
  return apiJson<Overview>(`/overview${query}`, {}, 30_000);
}
