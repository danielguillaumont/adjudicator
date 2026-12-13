import { apiJson, writeHeaders } from "@/lib/api";
import type { LedgerPayload } from "@/lib/ledger-format";

export type LedgerRow = {
  seq: number;
  tenantId: string | null;
  tenantName: string | null;
  entryType: string;
  entryLabel: string;
  actor: string;
  payload: LedgerPayload;
  payloadSha256: string;
  prevHash: string;
  entryHash: string;
  createdAt: string;
  verified: boolean;
  problem: string | null;
};

export type LedgerPage = {
  entries: LedgerRow[];
  nextBeforeSeq: number | null;
  entryTypes: Record<string, string>;
};

export type LedgerVerifyResult = {
  ok: boolean;
  checked: number;
  artifactsChecked: number;
  headSeq: number | null;
  headHash: string | null;
  brokenSeq: number | null;
  message: string;
  publicKeyId: string | null;
};

export type LedgerQuery = { entryType?: string; tenantId?: string; beforeSeq?: number; limit?: number };

export function getLedger(query: LedgerQuery = {}): Promise<LedgerPage> {
  const params = new URLSearchParams();
  if (query.entryType) params.set("entryType", query.entryType);
  if (query.tenantId) params.set("tenantId", query.tenantId);
  if (query.beforeSeq) params.set("beforeSeq", String(query.beforeSeq));
  params.set("limit", String(query.limit ?? 50));
  return apiJson<LedgerPage>(`/ledger?${params.toString()}`);
}

/** Full re-walk of the chain, signatures and artifact files; can take a few seconds. */
export function verifyLedger(): Promise<LedgerVerifyResult> {
  return apiJson<LedgerVerifyResult>("/ledger/verify", {}, 60_000);
}

export type Checkpoint = { seq: number; treeSize: number; rootHash: string; createdAt: string; created: boolean };
export type CheckpointTimestamp = { seq: number; checkpointSeq: number; tsa: string; genTime: string; verified: boolean; message: string };
export type CheckpointList = {
  algorithm: string;
  checkpoints: Checkpoint[];
  timestamps?: CheckpointTimestamp[];
  timestampsEnabled?: boolean;
};

/** Signed Merkle tree heads over the ledger (ADR 0023). */
export function getCheckpoints(): Promise<CheckpointList> {
  return apiJson<CheckpointList>("/ledger/checkpoints");
}

export function createCheckpoint(): Promise<Checkpoint> {
  return apiJson<Checkpoint>("/ledger/checkpoints", { method: "POST", headers: writeHeaders() });
}

/** Opt-in RFC 3161 timestamp on the latest checkpoint; only its hash is sent (ADR 0024). */
export function createTimestamp(): Promise<CheckpointTimestamp> {
  return apiJson<CheckpointTimestamp>("/ledger/timestamps", { method: "POST", headers: writeHeaders() }, 60_000);
}
