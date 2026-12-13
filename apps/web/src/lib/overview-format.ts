/** Pure helpers for the Overview and Runs screens (no React, no fetch). */

export type ChangeKind = "new_fail" | "new_pass" | "changed" | "new_check" | "removed_check";

export const CHANGE_LABELS: Record<ChangeKind, string> = {
  new_fail: "New failures",
  changed: "Other changes",
  new_pass: "Now passing",
  new_check: "New checks",
  removed_check: "Removed checks",
};

/** Singular and plural phrases for count lines ("1 new failure", "3 new failures"). */
const CHANGE_COUNT_WORDS: Record<ChangeKind, [string, string]> = {
  new_fail: ["new failure", "new failures"],
  changed: ["other change", "other changes"],
  new_pass: ["now passing", "now passing"],
  new_check: ["new check", "new checks"],
  removed_check: ["removed check", "removed checks"],
};

export const CHANGE_ORDER: ChangeKind[] = ["new_fail", "changed", "new_pass", "new_check", "removed_check"];

/** "3 hours ago", "2 days ago": how old the latest evidence is at the status time. */
export function ageText(iso: string | null, at: string): string {
  if (!iso) return "Never";
  const ms = new Date(at).getTime() - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "Unknown";
  if (ms < 0) return "In the future";
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 1) return "Less than an hour ago";
  if (hours < 48) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.floor(hours / 24);
  return `${days} days ago`;
}

/** "Ran on 26 of the last 30 days; 4 days unknown." Counts only. */
export function collectionLine(collected: number, windowDays: number): string {
  const unknown = windowDays - collected;
  const base = `Ran on ${collected} of the last ${windowDays} days`;
  if (unknown === 0) return `${base}.`;
  return `${base}; ${unknown} day${unknown === 1 ? "" : "s"} unknown.`;
}

/** Controls needing attention first; satisfied last. A count, never a percentage. */
export function postureLine(counts: Record<string, number>): string {
  const failing = counts.failing ?? 0;
  const conflicting = counts.conflicting ?? 0;
  const partial = counts.partial ?? 0;
  const stale = counts.stale ?? 0;
  const noEvidence = counts.no_evidence ?? 0;
  const parts: string[] = [];
  if (failing) parts.push(`${failing} failing`);
  if (conflicting) parts.push(`${conflicting} conflicting`);
  if (partial) parts.push(`${partial} partial`);
  if (stale) parts.push(`${stale} stale`);
  if (noEvidence) parts.push(`${noEvidence} without evidence`);
  return parts.length ? parts.join(", ") : "Nothing failing, partial or stale";
}

export function changeCountLine(counts: Partial<Record<ChangeKind, number>>, unchanged: number): string {
  const parts = CHANGE_ORDER.filter((k) => (counts[k] ?? 0) > 0).map((k) => {
    const n = counts[k] ?? 0;
    return `${n} ${CHANGE_COUNT_WORDS[k][n === 1 ? 0 : 1]}`;
  });
  const head = parts.length ? parts.join(" · ") : "No changes";
  return `${head} · ${unchanged} unchanged`;
}

/** "1 stale grant · latest snapshot 27 Nov 2026" for the overview's access card. */
export function accessLine(a: { stale: number; snapshotTakenAt: string | null; lastReview: { completedAt: string } | null }): string {
  const parts: string[] = [];
  parts.push(a.stale === 1 ? "1 reviewed grant changed since" : `${a.stale} reviewed grants changed since`);
  if (a.snapshotTakenAt) parts.push(`latest snapshot ${shortDay(a.snapshotTakenAt)}`);
  return parts.join(" · ");
}

const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function shortDay(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "unknown" : `${d.getUTCDate()} ${SHORT_MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}
