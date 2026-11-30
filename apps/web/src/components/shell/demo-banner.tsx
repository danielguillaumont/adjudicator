import { DEMO_RECORDED_AT } from "@/lib/clock";
import { SITE_PATH, STATIC_DEMO } from "@/lib/demo-mode";

const REPO = "https://github.com/danielguillaumont/adjudicator#try-it-in-60-seconds";

function recordedOn(value: string | null): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** Always visible in the static demo: what this is, and where the real thing is. */
export function DemoBanner() {
  if (!STATIC_DEMO) return null;
  const when = recordedOn(DEMO_RECORDED_AT);
  return (
    <div
      role="region"
      aria-label="About this demo"
      className="fixed inset-x-0 bottom-0 z-30 flex min-h-10 flex-wrap items-center justify-center gap-x-4 gap-y-1 border-t border-warning-border bg-warning-surface px-4 py-2 text-center text-[13px] text-warning-text"
    >
      <strong className="font-semibold">Fictional data · read-only demo</strong>
      <span>
        Harbourline Dental Group (fictional){when ? `, recorded ${when}` : ""}. Nothing here can change anything.
      </span>
      <a href={SITE_PATH} className="underline underline-offset-2 hover:text-text-primary">
        About Adjudicator
      </a>
      <a href={REPO} className="underline underline-offset-2 hover:text-text-primary">
        Run it locally
      </a>
    </div>
  );
}
