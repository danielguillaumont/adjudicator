/** Pure helpers for the Policy documents screen. */

export type DocumentState = "current" | "due_soon" | "overdue";

export const CADENCE_OPTIONS = ["monthly", "quarterly", "twice a year", "annually", "every two years"] as const;

/** "nist-csf-2 GV.PO-01, iso-27001-2022 5.1" → controls, or a plain-English problem. */
export function parseControls(text: string): { controls: { framework: string; ref: string }[] } | { problem: string } {
  const parts = text
    .split(/[,;\n]/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (parts.length === 0) return { problem: "Name at least one control, like nist-csf-2 GV.PO-01." };
  const controls = [];
  for (const part of parts) {
    const [framework, ref, ...rest] = part.split(/\s+/);
    if (!framework || !ref || rest.length > 0) {
      return { problem: `“${part}” should be a framework key and a control, like nist-csf-2 GV.PO-01.` };
    }
    controls.push({ framework, ref });
  }
  return { controls };
}

/** The tone of a document's state chip. */
export function stateTone(state: DocumentState | null): "danger" | "warning" | "success" | "neutral" {
  if (state === "overdue") return "danger";
  if (state === "due_soon") return "warning";
  if (state === "current") return "success";
  return "neutral";
}
