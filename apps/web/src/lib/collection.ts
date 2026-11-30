import { apiJson, writeHeaders } from "@/lib/api";
import type { Tenant } from "@/lib/runs";

export type IngestToken = {
  id: string;
  name: string;
  scope: string;
  createdAt: string;
  lastUsedAt: string | null;
  revokedAt: string | null;
};

export type IngestTokenList = { tenant: Tenant; tokens: IngestToken[] };
export type IngestTokenCreated = { token: string; ingestToken: IngestToken };

export function getTokens(): Promise<IngestTokenList> {
  return apiJson<IngestTokenList>("/collection/tokens");
}

export function createToken(name: string): Promise<IngestTokenCreated> {
  return apiJson<IngestTokenCreated>("/collection/tokens", {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ name }),
  });
}

export function revokeToken(id: string): Promise<IngestToken> {
  return apiJson<IngestToken>(`/collection/tokens/${encodeURIComponent(id)}/revoke`, {
    method: "POST",
    headers: writeHeaders(),
  });
}
