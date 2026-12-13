import { apiJson, writeHeaders } from "@/lib/api";
import type { FrameworkSummary, MappingOrigin, MappingStatus } from "@/lib/frameworks-format";

export type ControlMapping = {
  id: string;
  checkRef: string;
  checkTitle: string;
  origin: MappingOrigin;
  status: MappingStatus;
};

export type ControlRow = {
  ref: string;
  title: string;
  family: string | null;
  text: string | null;
  textSource: "catalog" | "owner" | null;
  mappings: ControlMapping[];
};

export type FrameworkDetail = FrameworkSummary & { controls: ControlRow[] };

export type MappingRow = {
  id: string;
  checkRef: string;
  checkTitle: string;
  tool: "scubagear" | "maester" | "prowler" | "tcm" | "checks" | "manual";
  framework: string;
  frameworkName: string;
  controlRef: string;
  controlTitle: string;
  origin: MappingOrigin;
  status: MappingStatus;
  rationale: string;
  citationExcerpt: string | null;
  suggestedBy: string | null;
  createdAt: string;
  decidedAt: string | null;
  decidedBy: string | null;
  decisionNote: string | null;
};

export type CheckRow = { checkRef: string; tool: string; title: string; approvedMappings: number };

export type AiStatus = { enabled: boolean; provider: string; model: string | null; sends: string };

export type SuggestionResponse = { created: MappingRow[]; alreadyMapped: string[]; message: string };

const jsonWriteHeaders = () => writeHeaders({ "content-type": "application/json" });

export function listFrameworks(): Promise<FrameworkSummary[]> {
  return apiJson<FrameworkSummary[]>("/frameworks");
}

export function getFramework(key: string): Promise<FrameworkDetail> {
  return apiJson<FrameworkDetail>(`/frameworks/${encodeURIComponent(key)}`);
}

export function listMappings(query: { status?: MappingStatus; framework?: string; limit?: number } = {}): Promise<MappingRow[]> {
  const params = new URLSearchParams();
  if (query.status) params.set("status", query.status);
  if (query.framework) params.set("framework", query.framework);
  params.set("limit", String(query.limit ?? 200));
  return apiJson<MappingRow[]>(`/mappings?${params.toString()}`);
}

export function decideMapping(id: string, decision: "approve" | "reject", note?: string): Promise<MappingRow> {
  return apiJson<MappingRow>(`/mappings/${encodeURIComponent(id)}/decision`, {
    method: "POST",
    headers: jsonWriteHeaders(),
    body: JSON.stringify({ decision, note: note?.trim() || null }),
  });
}

export function searchChecks(q: string): Promise<CheckRow[]> {
  const params = new URLSearchParams({ q, limit: "20" });
  return apiJson<CheckRow[]>(`/checks?${params.toString()}`);
}

export function getAiStatus(): Promise<AiStatus> {
  return apiJson<AiStatus>("/ai");
}

/** Sends one request to the configured provider; only after explicit consent. */
export function suggestMappings(checkRef: string, framework: string, consent: boolean): Promise<SuggestionResponse> {
  return apiJson<SuggestionResponse>(
    "/mappings/suggestions",
    { method: "POST", headers: jsonWriteHeaders(), body: JSON.stringify({ checkRef, framework, consent }) },
    150_000,
  );
}
