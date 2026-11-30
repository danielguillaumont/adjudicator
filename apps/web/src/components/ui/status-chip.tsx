import { type ControlStatus, REVIEW_META, type ReviewStatus, STATUS_META, TONE_CLASSES } from "@/lib/dockets-format";

const chip = "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border px-2 text-[12px] font-medium leading-none";

/** A control status: always text and an icon (design system §20). */
export function StatusChip({ status }: { status: ControlStatus | "stale" }) {
  const meta = STATUS_META[status];
  return (
    <span className={`${chip} ${TONE_CLASSES[meta.tone]}`}>
      <span aria-hidden="true">{meta.icon}</span>
      {meta.label}
    </span>
  );
}

export function ReviewChip({ status }: { status: ReviewStatus }) {
  const meta = REVIEW_META[status];
  return (
    <span className={`${chip} ${TONE_CLASSES[meta.tone]}`}>
      <span aria-hidden="true">{meta.icon}</span>
      {meta.label}
    </span>
  );
}
