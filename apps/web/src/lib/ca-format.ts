/** Pure helpers for Conditional Access. No imports, so Node's test runner can load it. */

export const STATE_TONES: Record<string, "success" | "warning" | "neutral"> = {
  On: "success",
  "Report-only": "warning",
  Off: "neutral",
};

/** "6 policies: 4 on, 1 report-only, 1 off." */
export function stateCounts(labels: string[]): string {
  if (labels.length === 0) return "No policies.";
  const count = (label: string) => labels.filter((l) => l === label).length;
  const parts = [`${count("On")} on`, `${count("Report-only")} report-only`, `${count("Off")} off`];
  return `${labels.length} ${labels.length === 1 ? "policy" : "policies"}: ${parts.join(", ")}.`;
}

/** "150 days kept, 3 Jul 2026 to 29 Nov 2026 (Microsoft keeps 90)." */
export function daysKept(days: { day: string }[]): string {
  if (days.length === 0) return "No Secure Score days yet.";
  const label = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  return `${days.length} day${days.length === 1 ? "" : "s"} kept, ${label(days[0].day)} to ${label(days[days.length - 1].day)} (Microsoft keeps 90).`;
}
