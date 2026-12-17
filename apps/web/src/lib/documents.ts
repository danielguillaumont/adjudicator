import { apiJson, writeHeaders } from "@/lib/api";
import type { DocumentState } from "@/lib/documents-format";

export type PolicyDocument = {
  id: string;
  title: string;
  owner: string;
  location: string;
  reviewEveryDays: number;
  cadence: string;
  version: string | null;
  state: DocumentState | null;
  stateLabel: string | null;
  reason: string | null;
  lastReviewed: string | null;
  nextReview: string | null;
  controls: { framework: string; ref: string; title: string }[];
  reviews: { reviewedAt: string; reviewer: string; version: string; note: string }[];
};
export type DocumentsOverview = {
  tenant: { id: string; displayName: string } | null;
  at: string;
  documents: PolicyDocument[];
};
export type DocumentWrite = { message: string; document: PolicyDocument };

function post<T>(path: string, body: unknown): Promise<T> {
  return apiJson<T>(path, {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
}

export function getDocuments(): Promise<DocumentsOverview> {
  return apiJson<DocumentsOverview>("/documents");
}

export function addDocument(body: {
  tenantId: string;
  title: string;
  owner: string;
  location: string;
  reviewEvery: string;
  version: string;
  lastReviewedAt: string;
  controls: { framework: string; ref: string }[];
}): Promise<DocumentWrite> {
  return post<DocumentWrite>("/documents", body);
}

export function reviewDocument(
  id: string,
  body: { tenantId: string; reviewer: string; version: string; note: string },
): Promise<DocumentWrite> {
  return post<DocumentWrite>(`/documents/${encodeURIComponent(id)}/reviews`, body);
}
