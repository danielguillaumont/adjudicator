import { apiJson, writeHeaders } from "@/lib/api";
import type { ChangeKind } from "@/lib/overview-format";
import type { Outcome, Tool } from "@/lib/runs-format";

export type Tenant = {
  id: string;
  displayName: string;
  tenantGuid: string | null;
  primaryDomain: string;
  isDemo: boolean;
  createdAt: string;
};

export type RunSummary = {
  id: string;
  tenantId: string;
  tenantName: string;
  tool: Tool | "manual";
  toolVersion: string;
  executedAt: string;
  importedAt: string;
  artifactSha256: string;
  parserVersion: string;
  resultCount: number;
  outcomeCounts: Partial<Record<Outcome, number>>;
};

export type ImportResponse = {
  created: boolean;
  tenantCreated: boolean;
  message: string;
  run: RunSummary;
  /** Every run from the file: one per tenant for a multi-tenant Maester report. */
  runs?: RunSummary[];
};

export function listTenants(): Promise<Tenant[]> {
  return apiJson<Tenant[]>("/tenants");
}

export function listRuns(limit = 20): Promise<RunSummary[]> {
  return apiJson<RunSummary[]>(`/runs?limit=${limit}`);
}

export function uploadRun(tool: Tool, file: File, tenantId: string | null): Promise<ImportResponse> {
  const form = new FormData();
  form.set("tool", tool);
  form.set("file", file);
  if (tenantId) form.set("tenantId", tenantId);
  // Large files take a while to hash and parse; allow two minutes.
  return apiJson<ImportResponse>(
    "/runs",
    { method: "POST", body: form, headers: writeHeaders() },
    120_000,
  );
}

export type RunResultRow = {
  id: string;
  checkRef: string;
  outcome: Outcome;
  severity: string | null;
  detailsRedacted: string;
  originalOutcome: Outcome | null;
  override: string | null;
  title: string;
  helpUrl: string | null;
};

export type RunDetail = RunSummary & { results: RunResultRow[] };

export type RunChange = {
  checkRef: string;
  title: string;
  kind: ChangeKind;
  before: Outcome | null;
  after: Outcome | null;
};

export type RunDiff = {
  before: RunSummary;
  after: RunSummary;
  changes: RunChange[];
  unchanged: number;
  counts: Partial<Record<ChangeKind, number>>;
};

export function listRunsBy(query: { tool?: Tool; tenantId?: string; limit?: number }): Promise<RunSummary[]> {
  const params = new URLSearchParams({ limit: String(query.limit ?? 200) });
  if (query.tool) params.set("tool", query.tool);
  if (query.tenantId) params.set("tenantId", query.tenantId);
  return apiJson<RunSummary[]>(`/runs?${params.toString()}`);
}

export function getRun(id: string): Promise<RunDetail> {
  return apiJson<RunDetail>(`/runs/${encodeURIComponent(id)}`);
}

export function diffRun(id: string, against?: string): Promise<RunDiff> {
  const query = against ? `?against=${encodeURIComponent(against)}` : "";
  return apiJson<RunDiff>(`/runs/${encodeURIComponent(id)}/diff${query}`);
}
