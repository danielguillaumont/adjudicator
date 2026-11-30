import type { ReactNode } from "react";

import type { Tone } from "@/lib/campaigns-format";
import { TONE_CLASSES } from "@/lib/dockets-format";

export const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
export const labelClass = "text-[12px] font-medium text-text-secondary";
export const listClass = "divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]";

/** A small labelled chip. Text always carries the meaning; colour only reinforces it. */
export function Tag({ tone, children, title }: { tone: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex h-5 items-center whitespace-nowrap rounded-full border px-1.5 text-[11px] font-medium leading-none ${TONE_CLASSES[tone]}`}>
      {children}
    </span>
  );
}

/** Success or failure of a write, read out by screen readers. */
export function Notice({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <p role={tone === "danger" ? "alert" : "status"} data-testid="notice" className={`rounded-[10px] border px-4 py-2.5 text-[13px] ${TONE_CLASSES[tone]}`}>
      {children}
    </p>
  );
}

export type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };
