/** Pure helpers for frameworks and mappings. No imports, so Node's test runner can load it. */

export type MappingOrigin = "curated" | "ai_suggested" | "owner" | "derived";
export type MappingStatus = "pending" | "approved" | "rejected";

export type MappingCounts = { approved: number; pending: number; rejected: number };

export type FrameworkSummary = {
  key: string;
  name: string;
  version: string;
  licence: string;
  source: string | null;
  textIncluded: boolean;
  controlCount: number;
  mappedControlCount: number;
  ownerTextCount: number;
  mappings: MappingCounts;
  aiAvailable: boolean;
};

export const ORIGIN_LABELS: Record<MappingOrigin, string> = {
  curated: "Curated",
  ai_suggested: "AI suggestion",
  owner: "Added by you",
  derived: "Derived (crosswalk)",
};

export const STATUS_LABELS: Record<MappingStatus, string> = {
  pending: "Waiting for review",
  approved: "Approved",
  rejected: "Rejected",
};

/** One plain sentence on what text ships for this framework. */
export function textNote(framework: Pick<FrameworkSummary, "textIncluded" | "ownerTextCount">): string {
  if (framework.textIncluded) return "Full control text included.";
  if (framework.ownerTextCount > 0) {
    return `IDs and short titles only; your own text is attached to ${framework.ownerTextCount} controls on this machine.`;
  }
  return "IDs and short titles only. The text is licensed; attach your own copy with adj catalog import-text.";
}

/** "84 of 106 controls have an approved mapping" */
export function coverageLine(framework: Pick<FrameworkSummary, "mappedControlCount" | "controlCount">): string {
  const noun = framework.controlCount === 1 ? "control has" : "controls have";
  return `${framework.mappedControlCount} of ${framework.controlCount} ${noun} an approved mapping`;
}

/** Reviewable suggestions first, then the rest by framework order. */
export function sortForReview<T extends { status: MappingStatus; createdAt: string }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => {
    if ((a.status === "pending") !== (b.status === "pending")) return a.status === "pending" ? -1 : 1;
    return b.createdAt.localeCompare(a.createdAt);
  });
}

/** The specific reason a suggestion request can't be sent yet, or null when it can. */
export function suggestionBlocker(input: {
  aiEnabled: boolean;
  checkRef: string;
  framework: Pick<FrameworkSummary, "aiAvailable" | "name"> | null;
  consent: boolean;
}): string | null {
  if (!input.aiEnabled) {
    return "AI suggestions are off. Set ADJ_AI_PROVIDER, ADJ_AI_MODEL and ADJ_AI_API_KEY to turn them on.";
  }
  if (!input.checkRef.trim()) return "Choose a check first.";
  if (!input.framework) return "Choose a framework.";
  if (!input.framework.aiAvailable) {
    return `${input.framework.name} ships IDs only, so there is no text to ground a suggestion.`;
  }
  if (!input.consent) return "Tick the consent box to send this request.";
  return null;
}
