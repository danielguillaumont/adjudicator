import type { ReactNode } from "react";

/**
 * Wide tables scroll sideways on narrow screens. The wrapper is a labelled,
 * focusable region so keyboard users can scroll it too (WCAG 2.1.1).
 * `relative` keeps sr-only children from widening the page.
 */
export function TableScroll({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className="relative overflow-x-auto rounded-[10px] border border-border-subtle"
    >
      {children}
    </div>
  );
}
