/** Pure helpers for paths to tier 0. No imports, so Node's test runner can load it. */

export const KIND_LABELS: Record<string, string> = {
  member: "Member",
  guest: "Guest",
  group: "Group",
  service_principal: "App",
};

/** "8 hold a tier-0 role or permission directly; 8 more can obtain one." */
export function holdersLine(holders: number, direct: number): string {
  if (holders === 0) return "Nobody holds or can obtain a tier-0 role.";
  const indirect = holders - direct;
  const first = `${direct} ${direct === 1 ? "holds" : "hold"} a tier-0 role or permission directly`;
  return indirect > 0 ? `${first}; ${indirect} more can obtain one.` : `${first}.`;
}

/** "1 conflict across 4 rules." */
export function sodLine(matches: number, rules: number): string {
  const r = `${rules} rule${rules === 1 ? "" : "s"}`;
  if (matches === 0) return `Nobody matches any of the ${r}.`;
  return `${matches} conflict${matches === 1 ? "" : "s"} across ${r}.`;
}
