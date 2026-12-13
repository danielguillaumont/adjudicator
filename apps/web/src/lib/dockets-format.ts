/** Pure helpers for the Docket screen (no React, no fetch) so they can be unit-tested. */

export type ControlStatus = "failing" | "conflicting" | "partial" | "no_evidence" | "excepted" | "satisfied";
export type StatusFilter = ControlStatus | "stale" | "all";
export type ReviewStatus = "current" | "stale";
export type RulingDecision = "effective" | "ineffective" | "not_applicable";

export type EvidenceKind = "document" | "screenshot" | "access_review";

/** How a piece of manual evidence is described in a docket. */
export const EVIDENCE_KIND_LABELS: Record<EvidenceKind, string> = {
  document: "PDF",
  screenshot: "PNG",
  access_review: "Access review report (JSON)",
};

export const MAX_EXCEPTION_DAYS = 365;
export const MAX_EVIDENCE_BYTES = 20 * 1024 * 1024;

type Tone = "danger" | "warning" | "neutral" | "info" | "success";

/** Text and icon always; colour only reinforces (design system §20). */
export const STATUS_META: Record<ControlStatus | "stale", { label: string; icon: string; tone: Tone }> = {
  failing: { label: "Failing", icon: "✕", tone: "danger" },
  conflicting: { label: "Conflicting", icon: "⇄", tone: "danger" },
  partial: { label: "Partial", icon: "◐", tone: "warning" },
  no_evidence: { label: "No evidence", icon: "—", tone: "neutral" },
  excepted: { label: "Excepted", icon: "⊘", tone: "info" },
  satisfied: { label: "Satisfied", icon: "✓", tone: "success" },
  stale: { label: "Stale", icon: "◷", tone: "warning" },
};

export const REVIEW_META: Record<ReviewStatus, { label: string; icon: string; tone: Tone }> = {
  current: { label: "Current", icon: "✓", tone: "success" },
  stale: { label: "Stale", icon: "◷", tone: "warning" },
};

export const DECISION_LABELS: Record<RulingDecision, string> = {
  effective: "Effective",
  ineffective: "Not effective",
  not_applicable: "Not applicable",
};

export const TONE_CLASSES: Record<Tone, string> = {
  danger: "border-danger-border bg-danger-surface text-danger-text",
  warning: "border-warning-border bg-warning-surface text-warning-text",
  neutral: "border-neutral-status-border bg-neutral-status-surface text-neutral-status-text",
  info: "border-info-border bg-info-surface text-info-text",
  success: "border-success-border bg-success-surface text-success-text",
};

/** Worst first, the order of the navigator's filters. */
export const FILTER_ORDER: StatusFilter[] = ["all", "failing", "conflicting", "partial", "stale", "no_evidence", "excepted", "satisfied"];

export function filterLabel(filter: StatusFilter): string {
  return filter === "all" ? "All" : STATUS_META[filter].label;
}

export type FilterableRow = {
  ref: string;
  title: string;
  status: { status: ControlStatus; stale: boolean };
};

export function matchesFilter(row: FilterableRow, filter: StatusFilter): boolean {
  if (filter === "all") return true;
  if (filter === "stale") return row.status.stale;
  return row.status.status === filter;
}

export function filterControls<T extends FilterableRow>(rows: T[], filter: StatusFilter, query: string): T[] {
  const needle = query.trim().toLowerCase();
  return rows.filter(
    (row) =>
      matchesFilter(row, filter) &&
      (!needle || row.ref.toLowerCase().includes(needle) || row.title.toLowerCase().includes(needle)),
  );
}

export function filterCount(counts: Record<string, number>, filter: StatusFilter): number {
  if (filter === "all") {
    return (["failing", "conflicting", "partial", "no_evidence", "excepted", "satisfied"] as const).reduce(
      (sum, key) => sum + (counts[key] ?? 0),
      0,
    );
  }
  return counts[filter] ?? 0;
}

/** "12 of 30 runs" style sentence; counts only, never a percentage. */
export function checkCoverage(mapped: number, withResults: number): string {
  if (mapped === 0) return "No mapped checks";
  if (withResults === mapped) return mapped === 1 ? "1 mapped check" : `${mapped} mapped checks`;
  return `${withResults} of ${mapped} mapped checks have results`;
}

function startOfUtcDay(date: Date): number {
  return Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate());
}

/** Exception expiry from a date input ("2026-12-31"): the end of that UTC day. */
export function expiryFromDate(value: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const [year, month, dayOfMonth] = value.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, dayOfMonth, 23, 59, 59));
  if (date.getUTCMonth() !== month - 1) return null;
  return date.toISOString();
}

export function exceptionProblem(
  form: { justification: string; ownerName: string; expiresOn: string },
  now: Date,
): string | null {
  if (!form.justification.trim()) return "Write a justification: why the risk is accepted.";
  if (!form.ownerName.trim()) return "Name the person who owns this exception.";
  const expires = expiryFromDate(form.expiresOn);
  if (!expires) return "Choose an expiry date.";
  const expiry = new Date(expires);
  if (expiry.getTime() <= now.getTime()) return "The expiry date must be in the future.";
  const days = (startOfUtcDay(expiry) - startOfUtcDay(now)) / 86_400_000;
  if (days > MAX_EXCEPTION_DAYS) return `An exception can last at most ${MAX_EXCEPTION_DAYS} days.`;
  return null;
}

export function rulingProblem(form: { note: string; freshnessDays: number }): string | null {
  if (!form.note.trim()) return "Add a note explaining the ruling.";
  if (!Number.isInteger(form.freshnessDays) || form.freshnessDays < 1 || form.freshnessDays > 365) {
    return "Freshness must be between 1 and 365 days.";
  }
  return null;
}

export function evidenceProblem(title: string, file: { name: string; size: number } | null): string | null {
  if (!title.trim()) return "Give the file a short title.";
  if (!file) return "Choose a PDF or PNG file.";
  if (!/\.(pdf|png)$/i.test(file.name)) return "Only PDF documents and PNG screenshots can be attached.";
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_EVIDENCE_BYTES) return "The file is larger than 20 MB.";
  return null;
}

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

/** yyyy-mm-dd in UTC. */
export function utcDay(iso: string): string {
  return iso.slice(0, 10);
}

/**
 * The point in time a docket view is for, from the ``at`` URL parameter: a day
 * (YYYY-MM-DD, meaning the end of that UTC day) or a full ISO time. Anything
 * else, or a time in the future, means "now" (null).
 */
export function asOf(value: string | null, now: Date): string | null {
  if (!value) return null;
  const iso = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T23:59:59Z` : value;
  const time = new Date(iso);
  if (Number.isNaN(time.getTime())) return null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(value) && time.toISOString().slice(0, 10) !== value) return null;
  return time.getTime() >= now.getTime() ? null : time.toISOString().replace(".000Z", "Z");
}
