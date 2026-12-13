/** Pure helpers for the Writs (evidence packs) screen. */

export const MAX_PERIOD_DAYS = 400;

function utcDate(value: string): Date | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value ? null : date;
}

function iso(date: Date): string {
  return date.toISOString().slice(0, 10);
}

/** The default period: the 90 days ending today (UTC). */
export function defaultPeriod(today: Date): { from: string; to: string } {
  const to = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate()));
  const from = new Date(to.getTime() - 89 * 86_400_000);
  return { from: iso(from), to: iso(to) };
}

export function periodDays(from: string, to: string): number | null {
  const a = utcDate(from);
  const b = utcDate(to);
  if (!a || !b) return null;
  return Math.round((b.getTime() - a.getTime()) / 86_400_000) + 1;
}

/** The same checks as the API, so the form explains itself before sending. */
export function periodProblem(from: string, to: string, today: Date): string | null {
  if (!utcDate(from)) return "Choose the first day of the period.";
  if (!utcDate(to)) return "Choose the last day of the period.";
  const days = periodDays(from, to) ?? 0;
  if (days < 1) return "The period starts after it ends. Swap the dates.";
  if (to > iso(today)) return `The period ends in the future. End it on or before ${iso(today)}.`;
  if (days > MAX_PERIOD_DAYS) return `A writ covers at most ${MAX_PERIOD_DAYS} days. Export one per audit period.`;
  return null;
}

/** File name from a Content-Disposition header, or a safe fallback. */
export function attachmentName(disposition: string | null, fallback = "writ.zip"): string {
  const match = disposition?.match(/filename="([^"/\\]+)"/);
  return match ? match[1] : fallback;
}

export function summaryPath(params: { framework: string; from: string; to: string; tenantId?: string }): string {
  const query = new URLSearchParams({ framework: params.framework, from: params.from, to: params.to });
  if (params.tenantId) query.set("tenantId", params.tenantId);
  return `/api/writs/summary?${query.toString()}`;
}

/** Unsigned OSCAL 1.2.3 export for the same settings (the signed copies are in the writ). */
export function oscalPath(
  kind: "assessment-results" | "poam",
  params: { framework: string; from: string; to: string; tenantId?: string },
): string {
  const query = new URLSearchParams({ framework: params.framework, from: params.from, to: params.to, kind });
  if (params.tenantId) query.set("tenantId", params.tenantId);
  return `/api/writs/oscal?${query.toString()}`;
}
