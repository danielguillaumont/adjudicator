/** Pure helpers for workload identities. No imports, so Node's test runner can load it. */

export type WorkloadLevel = "critical" | "high" | "medium" | "low" | "none";
export type Tone = "success" | "warning" | "danger" | "neutral" | "info";

export const LEVEL_ORDER: WorkloadLevel[] = ["critical", "high", "medium", "low", "none"];

export const LEVEL_META: Record<WorkloadLevel, { label: string; tone: Tone; icon: string }> = {
  critical: { label: "Critical", tone: "danger", icon: "▲" },
  high: { label: "High", tone: "danger", icon: "△" },
  medium: { label: "Medium", tone: "warning", icon: "◆" },
  low: { label: "Low", tone: "info", icon: "◇" },
  none: { label: "None", tone: "neutral", icon: "·" },
};

export const TIER_LABELS: Record<"tier0" | "high" | "standard" | "none", string> = {
  tier0: "As good as Global Administrator",
  high: "High-impact permissions",
  standard: "Standard permissions",
  none: "No permissions granted here",
};

/** "3 critical · 12 high · 40 medium", skipping zeros. */
export function levelCounts(counts: Record<WorkloadLevel, number>): string {
  const parts = LEVEL_ORDER.filter((level) => level !== "none" && counts[level] > 0).map(
    (level) => `${counts[level]} ${level}`,
  );
  return parts.length ? parts.join(" · ") : "Nothing above None";
}
