import type { ReactNode } from "react";

import { DEMO_READ_ONLY, STATIC_DEMO } from "@/lib/demo-mode";

/**
 * Wraps anything that writes. In the read-only demo it stays visible but disabled
 * (a disabled fieldset disables every control inside it), with a short note.
 */
export function WriteGate({ children }: { children: ReactNode }) {
  if (!STATIC_DEMO) return <>{children}</>;
  return (
    <div data-testid="read-only-demo">
      <p role="note" className="mb-2 text-[13px] text-warning-text">
        {DEMO_READ_ONLY}
      </p>
      <fieldset disabled className="m-0 min-w-0 border-0 p-0 opacity-70">
        {children}
      </fieldset>
    </div>
  );
}
