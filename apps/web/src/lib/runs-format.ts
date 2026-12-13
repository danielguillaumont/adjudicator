/**
 * Pure helpers for collection runs and uploads. No imports, so Node's test
 * runner can load this file directly.
 */
export type Tool = "scubagear" | "maester" | "prowler" | "tcm" | "checks";
export type Outcome = "pass" | "fail" | "warn" | "manual" | "skipped" | "error" | "not_applicable";

export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

export const TOOLS: Record<Tool, { label: string; file: string }> = {
  scubagear: { label: "ScubaGear", file: "ScubaResults_<id>.json from the ScubaGear output folder" },
  maester: { label: "Maester", file: "TestResults-<date>.json written by Invoke-Maester" },
  prowler: { label: "Prowler", file: "the .ocsf.json file from prowler m365 -M json-ocsf" },
  tcm: { label: "Microsoft TCM", file: "a collection saved by adj collect tcm --save" },
  checks: { label: "Custom checks", file: "a run written by adj checks run" },
};

/** Display order: what needs attention first. */
export const OUTCOME_ORDER: Outcome[] = ["fail", "warn", "error", "manual", "skipped", "not_applicable", "pass"];

export const OUTCOME_LABELS: Record<Outcome, string> = {
  pass: "Pass",
  fail: "Fail",
  warn: "Warning",
  manual: "Manual",
  skipped: "Skipped",
  error: "Error",
  not_applicable: "N/A",
};

/** "3 Fail · 2 Warning · 40 Pass": counts only, never a percentage. */
export function outcomeSummary(counts: Partial<Record<Outcome, number>>): string {
  const parts = OUTCOME_ORDER.filter((key) => (counts[key] ?? 0) > 0).map(
    (key) => `${counts[key]} ${OUTCOME_LABELS[key]}`,
  );
  return parts.length > 0 ? parts.join(" · ") : "No results";
}

/** A reason the file can't be uploaded, or null when it can. */
export function uploadProblem(file: { name: string; size: number } | null): string | null {
  if (file === null) return "Choose a results file first.";
  if (file.size === 0) return `${file.name} is empty. Pick the results file the tool wrote.`;
  if (file.size > MAX_UPLOAD_BYTES) return `${file.name} is larger than 50 MB. Upload only the JSON results file.`;
  if (!file.name.toLowerCase().endsWith(".json")) {
    return `${file.name} isn't a .json file. ScubaGear, Maester and Prowler results are JSON files.`;
  }
  return null;
}

/** "2026-09-01 06:04 UTC": runs are compared across time zones, so show UTC. */
export function formatUtc(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Unknown time";
  return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

export function shortHash(sha256: string): string {
  return sha256.slice(0, 12);
}
