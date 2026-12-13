import { apiJson, writeHeaders } from "@/lib/api";
import type { ControlStatus, EvidenceKind, ReviewStatus, RulingDecision } from "@/lib/dockets-format";
import type { Outcome, Tool } from "@/lib/runs-format";
import type { DayStatus, TimelineDay } from "@/lib/timeline-format";

export type StatusInfo = {
  status: ControlStatus;
  label: string;
  stale: boolean;
  reasons: string[];
  staleReasons: string[];
};

export type DocketControlRow = {
  ref: string;
  title: string;
  family: string | null;
  status: StatusInfo;
  mappedChecks: number;
  checksWithResults: number;
  manualEvidence: number;
  ruling: { decision: RulingDecision; reviewStatus: ReviewStatus } | null;
  exceptionExpiresAt: string | null;
};

export type DocketSummary = {
  tenantId: string;
  tenantName: string;
  framework: string;
  frameworkName: string;
  at: string;
  counts: Record<string, number>;
  controls: DocketControlRow[];
};

export type DocketCheck = {
  checkRef: string;
  title: string;
  tool: Tool;
  outcome: Outcome | null;
  executedAt: string | null;
  runId: string | null;
  severity: string | null;
  detailsRedacted: string | null;
  originalOutcome: Outcome | null;
  override: string | null;
  history: { outcome: Outcome; executedAt: string; runId: string }[];
};

export type ManualEvidenceRow = {
  id: string;
  title: string;
  kind: EvidenceKind;
  mediaType: string;
  size: number;
  sha256: string;
  collectedAt: string;
};

export type RulingRow = {
  id: string;
  decision: RulingDecision;
  note: string;
  author: string;
  createdAt: string;
  freshnessDays: number;
  reviewStatus: ReviewStatus | null;
  reviewReasons: string[];
};

export type ExceptionRow = {
  id: string;
  framework: string;
  frameworkName: string;
  controlRef: string;
  controlTitle: string;
  justification: string;
  ownerName: string;
  startsAt: string;
  expiresAt: string;
  createdAt: string;
  state: "active" | "expired" | "scheduled";
};

export type ControlDocket = {
  tenantId: string;
  tenantName: string;
  framework: string;
  frameworkName: string;
  textIncluded: boolean;
  at: string;
  ref: string;
  title: string;
  family: string | null;
  text: string | null;
  textSource: "catalog" | "owner" | null;
  freshnessDays: number;
  status: StatusInfo;
  checks: DocketCheck[];
  manualEvidence: ManualEvidenceRow[];
  ruling: RulingRow | null;
  earlierRulings: RulingRow[];
  exceptions: ExceptionRow[];
  witnesses?: WitnessSource[];
  disagreements?: DisagreementRow[];
};

/** A check that tests this control or the same setting from another tool (ADR 0021). */
export type WitnessCheck = {
  checkRef: string;
  title: string;
  outcome: Outcome | null;
  executedAt: string | null;
  runId: string | null;
  fresh: boolean;
  mapped: boolean;
  group: string | null;
};

export type WitnessSource = { tool: string; label: string; latestAt: string | null; fresh: boolean; checks: WitnessCheck[] };

export type DisagreementRow = { group: string; title: string; note: string | null; failing: WitnessCheck[]; passing: WitnessCheck[] };

export type DocketWrite = { message: string; docket: ControlDocket };

const enc = encodeURIComponent;

const atQuery = (at?: string | null) => (at ? `?at=${enc(at)}` : "");

/** ``at``: statuses as of that moment (ISO, UTC). Omitted means now. */
export function getDocketSummary(framework: string, at?: string | null): Promise<DocketSummary> {
  return apiJson<DocketSummary>(`/dockets/${enc(framework)}${atQuery(at)}`);
}

export function getControlDocket(framework: string, ref: string, at?: string | null): Promise<ControlDocket> {
  return apiJson<ControlDocket>(`/dockets/${enc(framework)}/controls/${enc(ref)}${atQuery(at)}`);
}

function postJson<T>(path: string, body: unknown): Promise<T> {
  return apiJson<T>(path, {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
}

export function recordRuling(
  framework: string,
  ref: string,
  body: { tenantId: string; decision: RulingDecision; note: string; freshnessDays: number },
): Promise<DocketWrite> {
  return postJson<DocketWrite>(`/dockets/${enc(framework)}/controls/${enc(ref)}/rulings`, body);
}

export function addException(
  framework: string,
  ref: string,
  body: { tenantId: string; justification: string; ownerName: string; expiresAt: string },
): Promise<DocketWrite> {
  return postJson<DocketWrite>(`/dockets/${enc(framework)}/controls/${enc(ref)}/exceptions`, body);
}

export function uploadEvidence(
  framework: string,
  ref: string,
  tenantId: string,
  title: string,
  file: File,
): Promise<DocketWrite> {
  const form = new FormData();
  form.set("tenantId", tenantId);
  form.set("title", title);
  form.set("file", file);
  return apiJson<DocketWrite>(
    `/dockets/${enc(framework)}/controls/${enc(ref)}/evidence`,
    { method: "POST", headers: writeHeaders(), body: form },
    120_000,
  );
}

export type TimelineChange = {
  checkRef: string;
  title: string | null;
  tool: string;
  before: Outcome;
  after: Outcome;
  at: string;
  runId: string;
  previousAt: string;
  previousRunId: string;
};

export type ControlTimeline = {
  tenantId: string;
  framework: string;
  ref: string;
  periodFrom: string;
  periodTo: string;
  mappedChecks: number;
  days: TimelineDay[];
  coverage: { days: number; counts: Record<DayStatus, number>; line: string };
  changes: TimelineChange[];
};

export function getControlTimeline(
  framework: string,
  ref: string,
  period: { from: string; to: string },
): Promise<ControlTimeline> {
  const query = new URLSearchParams({ from: period.from, to: period.to });
  return apiJson<ControlTimeline>(`/dockets/${enc(framework)}/controls/${enc(ref)}/timeline?${query.toString()}`);
}
