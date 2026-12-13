import { apiJson, refuseInDemo, writeHeaders } from "@/lib/api";
import type { Tenant } from "@/lib/runs";
import type { Counts, RequestStatus } from "@/lib/requests-format";

export type RequestLink = {
  id: string;
  kind: "control" | "document";
  origin: "suggested" | "owner";
  status: "pending" | "approved" | "rejected";
  reason: string;
  label: string;
  detail: string;
  hasEvidence: boolean;
  framework: string | null;
  controlRef: string | null;
  controlStatus: string | null;
  stale: boolean;
  evidenceId: string | null;
  artifactSha256: string | null;
};

export type EvidenceRequest = {
  id: string;
  position: number;
  ref: string;
  text: string;
  hint: string | null;
  due: string | null;
  status: RequestStatus;
  reason: string;
  links: RequestLink[];
};

export type RequestListDetail = {
  id: string;
  title: string;
  auditor: string | null;
  framework: string | null;
  sourceFile: string;
  sourceSha256: string;
  createdAt: string;
  at: string;
  counts: Counts;
  requests: EvidenceRequest[];
};

export type RequestListRow = {
  id: string;
  title: string;
  auditor: string | null;
  framework: string | null;
  sourceFile: string;
  createdAt: string;
  requests: number;
  counts: Counts;
};

export type RequestListIndex = { tenant: Tenant | null; lists: RequestListRow[] };

export function listRequestLists(): Promise<RequestListIndex> {
  return apiJson<RequestListIndex>("/requests");
}

export function getRequestList(id: string): Promise<RequestListDetail> {
  return apiJson<RequestListDetail>(`/requests/${encodeURIComponent(id)}`);
}

export function importRequestList(input: {
  tenantId: string;
  title: string;
  auditor: string;
  framework: string;
  file: File;
}): Promise<RequestListDetail> {
  refuseInDemo();
  const form = new FormData();
  form.set("tenantId", input.tenantId);
  form.set("title", input.title);
  if (input.auditor.trim()) form.set("auditor", input.auditor.trim());
  if (input.framework) form.set("framework", input.framework);
  form.set("file", input.file);
  return apiJson<RequestListDetail>("/requests", { method: "POST", headers: writeHeaders(), body: form }, 120_000);
}

export function decideLink(listId: string, linkId: string, decision: "approve" | "reject"): Promise<RequestListDetail> {
  refuseInDemo();
  return apiJson<RequestListDetail>(`/requests/${encodeURIComponent(listId)}/links/${encodeURIComponent(linkId)}/decision`, {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ decision }),
  });
}

export function linkControl(listId: string, requestId: string, framework: string, controlRef: string): Promise<RequestListDetail> {
  refuseInDemo();
  return apiJson<RequestListDetail>(`/requests/${encodeURIComponent(listId)}/requests/${encodeURIComponent(requestId)}/links`, {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ framework, controlRef }),
  });
}
