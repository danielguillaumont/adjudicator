import { API_PREFIX, apiJson, refuseInDemo, writeHeaders } from "@/lib/api";
import { ApiError, errorMessage, withTimeout } from "@/lib/request";
import type { Tenant } from "@/lib/runs";
import { attachmentName } from "@/lib/writs-format";

export type WritRow = {
  ledgerSeq: number;
  createdAt: string;
  actor: string;
  framework: string;
  frameworkName: string;
  periodFrom: string;
  periodTo: string;
  headSeq: number;
  manifestSha256: string;
  zipSha256: string;
  fileCount: number;
  includesRaw: boolean;
};

export type WritList = { tenant: Tenant | null; keyId: string | null; writs: WritRow[] };

export type WritRequest = {
  tenantId?: string;
  framework: string;
  periodFrom: string;
  periodTo: string;
  includeRaw: boolean;
};

export function listWrits(): Promise<WritList> {
  return apiJson<WritList>("/writs");
}

/** Build and download a signed writ. Recorded in the ledger by the API. */
export async function exportWrit(body: WritRequest): Promise<{ blob: Blob; fileName: string }> {
  return withTimeout(async (signal) => {
    refuseInDemo();
    const response = await fetch(`${API_PREFIX}/writs`, {
      method: "POST",
      headers: writeHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    });
    if (!response.ok) {
      let detail: unknown = null;
      try {
        detail = await response.json();
      } catch {
        detail = null;
      }
      throw new ApiError(errorMessage(response.status, detail), response.status);
    }
    return { blob: await response.blob(), fileName: attachmentName(response.headers.get("content-disposition")) };
  }, 120_000);
}
