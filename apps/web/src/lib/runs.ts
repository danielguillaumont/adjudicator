import { CLIENT_HEADER, apiJson } from "@/lib/api";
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
    { method: "POST", body: form, headers: { [CLIENT_HEADER]: "web" } },
    120_000,
  );
}
