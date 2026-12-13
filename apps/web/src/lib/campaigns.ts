import { API_PREFIX, apiJson, refuseInDemo, writeHeaders } from "@/lib/api";
import type {
  CampaignStatus,
  CoverageStatus,
  Decision,
  ItemFacts,
  ItemGroup,
  ItemReviewStatus,
  Progress,
  Recommendation,
  RemediationCounts,
  RemediationState,
} from "@/lib/campaigns-format";
import type { AssignmentType, PrincipalKind } from "@/lib/identity-format";
import { ApiError, errorMessage, withTimeout } from "@/lib/request";
import type { Tenant } from "@/lib/runs";
import { attachmentName } from "@/lib/writs-format";

export type CampaignScope = { groups: ItemGroup[]; groupKeys?: string[] | null };

export type CampaignSummary = {
  id: string;
  name: string;
  snapshotId: string;
  scope: CampaignScope;
  reviewers: Record<string, string>;
  dueAt: string;
  createdAt: string;
  createdBy: string;
  completedAt: string | null;
  status: CampaignStatus;
  items: number;
  progress: Progress;
  privilegedItems: number;
};

export type CampaignList = { tenant: Tenant | null; campaigns: CampaignSummary[] };

export type ReviewItem = {
  id: string;
  group: ItemGroup;
  reviewer: string;
  fingerprint: string;
  principal: { key: string; label: string; kind: PrincipalKind };
  resource: { name: string; privileged: boolean };
  assignmentType: AssignmentType;
  facts: ItemFacts;
  recommendations: Recommendation[];
  decision: Decision | null;
  justification: string | null;
  decidedBy: string | null;
  decidedAt: string | null;
  reviewStatus: ItemReviewStatus | null;
};

export type EvidenceLink = { framework: string; frameworkName: string; controlRef: string };

export type CampaignDetail = CampaignSummary & {
  snapshotTakenAt: string | null;
  groupLabels: Record<string, string>;
  itemList: ReviewItem[];
  evidence: EvidenceLink[];
};

export type CampaignWrite = { message: string; campaign: CampaignDetail };

export type CampaignPreview = {
  snapshotId: string;
  takenAt: string;
  items: number;
  byGroup: Record<string, number>;
  withRecommendations: number;
};

export type GroupChoice = { key: string; name: string; members: number };

export type BreakGlassChoice = { key: string; label: string; enabled: boolean | null; assignmentType: AssignmentType };

export type AccessSettings = {
  partnerDomains: string[];
  breakGlass: string[];
  globalAdminLimit: number;
  breakGlassChoices: BreakGlassChoice[];
};

export type CoverageGrant = {
  fingerprint: string;
  status: CoverageStatus;
  reason: string;
  principal: { key: string; label: string; kind: PrincipalKind };
  resource: { name: string; privileged: boolean };
  assignmentType: AssignmentType;
};

export type LastReview = { id: string; name: string; completedAt: string };

export type AccessCoverage = {
  snapshot: { id: string; takenAt: string } | null;
  lastReview: LastReview | null;
  counts: {
    unreviewed: number;
    current: number;
    stale: number;
    privilegedUnreviewed: number;
    notCovered: number;
    privilegedNotCovered: number;
  } | null;
  openCampaigns: number;
  overdueCampaigns: number;
  summary: string;
  grants: CoverageGrant[];
};

const enc = encodeURIComponent;

function send<T>(path: string, method: string, body: unknown, timeoutMs?: number): Promise<T> {
  return apiJson<T>(
    path,
    { method, headers: writeHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body) },
    timeoutMs,
  );
}

export function listCampaigns(): Promise<CampaignList> {
  return apiJson<CampaignList>("/access/campaigns");
}

export function getCampaign(id: string): Promise<CampaignDetail> {
  return apiJson<CampaignDetail>(`/access/campaigns/${enc(id)}`);
}

export function getCoverage(): Promise<AccessCoverage> {
  return apiJson<AccessCoverage>("/access/coverage");
}

export function listGroups(): Promise<{ groups: GroupChoice[] }> {
  return apiJson<{ groups: GroupChoice[] }>("/access/groups");
}

export function previewCampaign(scope: CampaignScope): Promise<CampaignPreview> {
  return send<CampaignPreview>("/access/campaigns/preview", "POST", { scope });
}

export function createCampaign(body: {
  name: string;
  scope: CampaignScope;
  reviewers: Partial<Record<ItemGroup, string>>;
  dueAt: string;
}): Promise<CampaignWrite> {
  return send<CampaignWrite>("/access/campaigns", "POST", body, 60_000);
}

export function decide(campaignId: string, itemIds: string[], decision: Decision, justification: string): Promise<CampaignWrite> {
  return send<CampaignWrite>(
    `/access/campaigns/${enc(campaignId)}/decisions`,
    "POST",
    { itemIds, decision, justification: justification.trim() || null },
    60_000,
  );
}

export function completeCampaign(campaignId: string): Promise<CampaignWrite> {
  return send<CampaignWrite>(`/access/campaigns/${enc(campaignId)}/complete`, "POST", {}, 60_000);
}

export function getSettings(): Promise<AccessSettings> {
  return apiJson<AccessSettings>("/access/settings");
}

export function saveSettings(body: { partnerDomains: string[]; breakGlass: string[]; globalAdminLimit: number }): Promise<AccessSettings> {
  return send<AccessSettings>("/access/settings", "PUT", body);
}

/** Download one reviewer's sheet (or every item when reviewer is null). Recorded in the ledger. */
export function exportSheet(
  campaignId: string,
  reviewer: string | null,
  format: "xlsx" | "csv",
): Promise<{ blob: Blob; fileName: string }> {
  return withTimeout(async (signal) => {
    refuseInDemo();
    const response = await fetch(`${API_PREFIX}/access/campaigns/${enc(campaignId)}/sheets`, {
      method: "POST",
      headers: writeHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ reviewer, format }),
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
  }, 60_000);
}

export function importSheet(campaignId: string, file: File): Promise<CampaignWrite> {
  const form = new FormData();
  form.set("file", file);
  return apiJson<CampaignWrite>(
    `/access/campaigns/${enc(campaignId)}/sheets/import`,
    { method: "POST", headers: writeHeaders(), body: form },
    120_000,
  );
}

export type RemediationRow = {
  id: string;
  itemId: string;
  principal: { key: string; label: string; kind: PrincipalKind };
  resource: { name: string; privileged: boolean };
  assignmentType: AssignmentType;
  state: RemediationState;
  stateLabel: string;
  action: string | null;
  blockedReason: string | null;
  error: string | null;
  mode: "script" | "direct" | null;
  executedAt: string | null;
  checkedAt: string | null;
};

export type RemediationView = {
  campaignId: string;
  items: RemediationRow[];
  counts: RemediationCounts;
  open: number;
  directExecutionEnabled: boolean;
};

export function getRemediation(campaignId: string): Promise<RemediationView> {
  return apiJson<RemediationView>(`/access/campaigns/${enc(campaignId)}/remediation`);
}

/** The revocation script. It holds real object IDs, so the caller must have the owner's opt-in. Ledgered. */
export function downloadScript(campaignId: string): Promise<{ blob: Blob; fileName: string }> {
  return withTimeout(async (signal) => {
    refuseInDemo();
    const response = await fetch(`${API_PREFIX}/access/campaigns/${enc(campaignId)}/remediation/script`, {
      method: "POST",
      headers: writeHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ includeRawIds: true }),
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
  }, 60_000);
}

/** Save a downloaded file through the browser. */
export function saveBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export type ReviewerQuality = {
  actor: string;
  decisions: number;
  items: number;
  kept: number;
  revoked: number;
  needsInfo: number;
  inBulk: number;
  bySheet: number;
  medianMsBetweenDecisions: number | null;
  flags: { code: string; text: string }[];
  rubberStamp: boolean;
};

export type CampaignQuality = {
  rules: Record<string, number>;
  reviewers: ReviewerQuality[];
  rubberStamps: string[];
  streaks: Record<string, { reviews: number; text: string }>;
};

export function getQuality(campaignId: string): Promise<CampaignQuality> {
  return apiJson<CampaignQuality>(`/access/campaigns/${enc(campaignId)}/quality`);
}

export function delegateItems(campaignId: string, itemIds: string[], toReviewer: string): Promise<CampaignWrite> {
  return send<CampaignWrite>(`/access/campaigns/${enc(campaignId)}/delegate`, "POST", { itemIds, toReviewer: toReviewer.trim() }, 60_000);
}

export function remindReviewers(campaignId: string): Promise<{ message: string; reviewers: Record<string, number> }> {
  return send(`/access/campaigns/${enc(campaignId)}/reminders`, "POST", {}, 60_000);
}
