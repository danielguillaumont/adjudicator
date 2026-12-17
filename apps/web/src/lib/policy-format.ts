/** "a1b2c3d4e5f6": the short form people read; the full hash is in the title. */
export function shortSha(sha: string): string {
  return sha.slice(0, 12);
}

/** "No drift: Adjudicator matches the repository." or "2 differences from the repository." */
export function driftSummary(drift: string[]): string {
  if (drift.length === 0) return "No drift: Adjudicator matches the repository.";
  return `${drift.length} difference${drift.length === 1 ? "" : "s"} from the repository.`;
}
