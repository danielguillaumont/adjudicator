/** Pure helpers for a control's timeline and period coverage (no React, no fetch). */

export type DayStatus = "satisfied" | "stale" | "conflicting" | "partial" | "failing" | "excepted" | "no_evidence" | "unknown";

export type TimelineDay = { day: string; status: DayStatus; reasons: string[] };

export const DEFAULT_TIMELINE_DAYS = 90;

/** The claim first, then what undermines it (same order as the API and the writ). */
export const DAY_ORDER: DayStatus[] = ["satisfied", "stale", "conflicting", "partial", "failing", "excepted", "no_evidence", "unknown"];

/** Colour reinforces the label; every cell also carries its day and status as text. */
export const DAY_META: Record<DayStatus, { label: string; cell: string }> = {
  satisfied: { label: "Satisfied", cell: "bg-success" },
  stale: { label: "Stale", cell: "bg-warning/45" },
  conflicting: { label: "Conflicting", cell: "bg-danger/45" },
  partial: { label: "Partial", cell: "bg-warning" },
  failing: { label: "Failing", cell: "bg-danger" },
  excepted: { label: "Excepted", cell: "bg-info" },
  no_evidence: { label: "No evidence", cell: "bg-neutral-status" },
  unknown: { label: "Unknown", cell: "border border-dashed border-border-strong bg-transparent" },
};

function iso(date: Date): string {
  return date.toISOString().slice(0, 10);
}

/** The default period: the 90 days ending on ``end`` (YYYY-MM-DD, UTC). */
export function timelinePeriod(end: string): { from: string; to: string } {
  const last = new Date(`${end}T00:00:00Z`);
  const first = new Date(last.getTime() - (DEFAULT_TIMELINE_DAYS - 1) * 86_400_000);
  return { from: iso(first), to: iso(last) };
}

/** Consecutive runs of days with ``status``, as [first, last] pairs. */
export function statusRanges(days: TimelineDay[], status: DayStatus): [string, string][] {
  const out: [string, string][] = [];
  let start: string | null = null;
  let previous: string | null = null;
  for (const d of days) {
    if (d.status === status) {
      if (start === null) start = d.day;
      previous = d.day;
    } else if (start !== null && previous !== null) {
      out.push([start, previous]);
      start = null;
    }
  }
  if (start !== null && previous !== null) out.push([start, previous]);
  return out;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function shortDay(day: string): string {
  const [, month, date] = day.split("-").map(Number);
  return `${date} ${MONTHS[month - 1]}`;
}

/** "30 Oct to 3 Nov; 12 Nov" — at most ``limit`` ranges, then "and N more". */
export function rangesText(ranges: [string, string][], limit = 6): string {
  const shown = ranges.slice(0, limit).map(([a, b]) => (a === b ? shortDay(a) : `${shortDay(a)} to ${shortDay(b)}`));
  const more = ranges.length - limit;
  return shown.join("; ") + (more > 0 ? ` and ${more} more` : "");
}
