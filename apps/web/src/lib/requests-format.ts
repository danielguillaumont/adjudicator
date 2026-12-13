/** Pure helpers for evidence request lists. No imports, so Node's test runner can load it. */

export type RequestStatus = "provided" | "partial" | "missing";
export type Tone = "success" | "warning" | "danger" | "neutral" | "info";

export const REQUEST_META: Record<RequestStatus, { label: string; tone: Tone; icon: string }> = {
  provided: { label: "Provided", tone: "success", icon: "✓" },
  partial: { label: "Partial", tone: "warning", icon: "◐" },
  missing: { label: "Missing", tone: "danger", icon: "○" },
};

export type Counts = { provided: number; partial: number; missing: number };

/** "4 provided · 1 partial · 2 missing", skipping zeros except when everything is zero. */
export function countsLine(counts: Counts): string {
  const parts = (["provided", "partial", "missing"] as const)
    .filter((key) => counts[key] > 0)
    .map((key) => `${counts[key]} ${key}`);
  return parts.length ? parts.join(" · ") : "No requests";
}

/** The export link for a list (same origin). */
export function exportHref(listId: string, format: "csv" | "xlsx"): string {
  return `/api/requests/${encodeURIComponent(listId)}/export?format=${format}`;
}

/** Problems with the upload form, before sending anything. */
export function uploadProblem(title: string, file: { name: string; size: number } | null): string | null {
  if (!title.trim()) return "Give the list a title, such as the audit's name.";
  if (!file) return "Choose the auditor's list (.csv or .xlsx).";
  if (!/\.(csv|xlsx)$/i.test(file.name)) return "Upload the request list as .csv or .xlsx.";
  if (file.size > 5 * 1024 * 1024) return "The file is larger than 5 MB.";
  return null;
}
