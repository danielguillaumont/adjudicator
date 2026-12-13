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
