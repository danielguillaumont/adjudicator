import type { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";

/** Empty state: what this area is for, why it is empty, the next useful action (§25). */
export function EmptyState({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="rounded-[10px] border border-border-subtle bg-surface p-6">
      <h2 className="text-[16px] font-semibold text-text-primary">{title}</h2>
      <div className="mt-2 max-w-[760px] text-[14px] leading-[21px] text-text-secondary">{children}</div>
      {action && <div className="mt-5 flex flex-wrap gap-2.5">{action}</div>}
    </section>
  );
}

/** Error state: what failed, whether anything was saved, what to do next (§27). */
export function ErrorState({ title, message, action }: { title: string; message: string; action?: ReactNode }) {
  return (
    <section role="alert" className="rounded-[10px] border border-danger-border bg-danger-surface p-5">
      <div className="flex items-start gap-3">
        <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-danger-text" strokeWidth={1.8} />
        <div className="min-w-0">
          <h2 className="text-[14px] font-semibold text-danger-text">{title}</h2>
          <p className="mt-1 text-[13px] leading-[19px] text-text-secondary">{message}</p>
          {action && <div className="mt-3">{action}</div>}
        </div>
      </div>
    </section>
  );
}

export function LoadingRows({ label, rows = 3 }: { label: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" data-loading="true" className="space-y-2">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="h-11 animate-pulse rounded-[7px] bg-surface" />
      ))}
    </div>
  );
}
