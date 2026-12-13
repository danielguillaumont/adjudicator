/**
 * Pure helpers for Microsoft TCM configuration drift. No imports, so Node's test runner
 * can load this file directly.
 */
export type DriftStatus = "active" | "fixed" | "gone";

export const DRIFT_STATUS_LABELS: Record<DriftStatus, string> = {
  active: "Active",
  gone: "No longer reported",
  fixed: "Fixed",
};

export const DRIFT_STATUS_HELP: Record<DriftStatus, string> = {
  active: "Microsoft TCM reports this drift now.",
  gone: "It stopped being reported without being fixed, for example after a baseline change.",
  fixed: "Microsoft TCM reported it fixed. Microsoft deletes fixed drifts after 30 days; this record stays.",
};

export type DriftedProperty = { propertyName?: unknown; currentValue?: unknown; desiredValue?: unknown };

function text(value: unknown): string {
  if (value === null || value === undefined || value === "") return "(empty)";
  if (Array.isArray(value)) return value.length === 0 ? "(empty)" : value.map(text).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** "State is Disabled, expected Enabled." */
export function propertyLine(prop: DriftedProperty): string {
  const name = typeof prop.propertyName === "string" && prop.propertyName ? prop.propertyName : "A property";
  const current = text(prop.currentValue);
  if (!("desiredValue" in prop)) return `${name} is ${current}.`;
  return `${name} is ${current}, expected ${text(prop.desiredValue)}.`;
}

/** "microsoft.entra.conditionalaccesspolicy" → "Entra · conditional access policy". */
export function resourceTypeLabel(resourceType: string): string {
  const parts = resourceType.split(".");
  if (parts.length < 3 || parts[0] !== "microsoft") return resourceType;
  const workloads: Record<string, string> = {
    entra: "Entra",
    aad: "Entra",
    exchange: "Exchange",
    teams: "Teams",
    intune: "Intune",
    compliance: "Purview",
    securityandcompliance: "Purview",
    sharepoint: "SharePoint",
    defender: "Defender",
  };
  const workload = workloads[parts[1]] ?? parts[1];
  return `${workload} · ${parts.slice(2).join(".")}`;
}

/** Whole days between two instants, for "lasted 3 days". */
export function daysBetween(fromIso: string, toIso: string): number {
  const ms = new Date(toIso).getTime() - new Date(fromIso).getTime();
  if (Number.isNaN(ms) || ms < 0) return 0;
  return Math.round(ms / 86_400_000);
}

export function durationText(fromIso: string, toIso: string | null, status: DriftStatus): string {
  if (toIso === null || status === "active") return "still active";
  const days = daysBetween(fromIso, toIso);
  return days === 0 ? "less than a day" : `${days} day${days === 1 ? "" : "s"}`;
}
