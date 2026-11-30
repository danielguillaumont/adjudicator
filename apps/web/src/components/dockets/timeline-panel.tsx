"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { SectionTitle } from "@/components/ui/page";
import { ErrorState, LoadingRows } from "@/components/ui/states";
import { type ControlDocket, type ControlTimeline, getControlTimeline } from "@/lib/dockets";
import { OUTCOME_LABELS, formatUtc } from "@/lib/runs-format";
import { DAY_META, DAY_ORDER, rangesText, shortDay, statusRanges, timelinePeriod } from "@/lib/timeline-format";

type Load = { state: "loading" } | { state: "ready"; data: ControlTimeline } | { state: "error"; message: string };

const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";

function Strip({ timeline }: { timeline: ControlTimeline }) {
  const { days } = timeline;
  return (
    <div>
      <ol
        className="grid h-6 gap-px"
        style={{ gridTemplateColumns: `repeat(${days.length}, minmax(0, 1fr))` }}
        aria-label={`Daily status, ${shortDay(timeline.periodFrom)} to ${shortDay(timeline.periodTo)}`}
      >
        {days.map((d) => (
          <li
            key={d.day}
            title={`${d.day}: ${DAY_META[d.status].label}${d.reasons.length ? `. ${d.reasons.join(" ")}` : ""}`}
            className={`rounded-[1px] ${DAY_META[d.status].cell}`}
          >
            <span className="sr-only">
              {d.day} {DAY_META[d.status].label}
            </span>
          </li>
        ))}
      </ol>
      <div className="mt-1 flex justify-between text-[11px] text-text-muted" aria-hidden="true">
        <span>{shortDay(timeline.periodFrom)}</span>
        <span>{shortDay(timeline.periodTo)}</span>
      </div>
    </div>
  );
}

function Legend({ timeline }: { timeline: ControlTimeline }) {
  return (
    <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-[12px] text-text-secondary" aria-label="Days per status">
      {DAY_ORDER.filter((s) => (timeline.coverage.counts[s] ?? 0) > 0).map((s) => (
        <li key={s} className="flex items-center gap-1.5">
          <span aria-hidden="true" className={`inline-block size-2.5 rounded-[2px] ${DAY_META[s].cell}`} />
          {DAY_META[s].label} {timeline.coverage.counts[s]}
        </li>
      ))}
    </ul>
  );
}

function Changes({ timeline }: { timeline: ControlTimeline }) {
  if (timeline.changes.length === 0) {
    return <p className="text-[13px] text-text-secondary">No mapped check changed its result between runs in this period.</p>;
  }
  return (
    <ul className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]">
      {timeline.changes.map((c) => (
        <li key={`${c.runId}-${c.checkRef}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
          <span className="min-w-0">
            <span className="font-technical text-text-primary">{c.checkRef.split(":")[1] ?? c.checkRef}</span>{" "}
            <span className={c.after === "fail" ? "text-danger-text" : "text-text-secondary"}>
              {OUTCOME_LABELS[c.before]} → {OUTCOME_LABELS[c.after]}
            </span>
            {c.title && <span className="block text-[12px] text-text-muted">{c.title}</span>}
          </span>
          <span className="text-[12px] text-text-muted">
            <Link href={`/runs?run=${c.previousRunId}`} className="text-text-secondary underline decoration-text-muted underline-offset-2">
              Run on {formatUtc(c.previousAt).slice(0, 10)}
            </Link>{" "}
            →{" "}
            <Link href={`/runs?run=${c.runId}`} className="text-text-secondary underline decoration-text-muted underline-offset-2">
              run on {formatUtc(c.at).slice(0, 10)}
            </Link>
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Daily status over a period, measured coverage and check changes for one control. */
export function TimelinePanel({ docket, endDay }: { docket: ControlDocket; endDay: string }) {
  const [period, setPeriod] = useState(() => timelinePeriod(endDay));
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const valid = /^\d{4}-\d{2}-\d{2}$/.test(period.from) && /^\d{4}-\d{2}-\d{2}$/.test(period.to);

  useEffect(() => {
    if (!valid) return;
    getControlTimeline(docket.framework, docket.ref, period)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [docket.framework, docket.ref, period, valid]);

  const change = (next: { from: string; to: string }) => {
    setLoad({ state: "loading" });
    setPeriod(next);
  };

  return (
    <section aria-labelledby="timeline-title">
      <SectionTitle aside="Measured from runs, never interpolated">
        <span id="timeline-title">Over the period</span>
      </SectionTitle>
      <div className="mb-4 grid max-w-[380px] grid-cols-2 gap-3">
        <div>
          <label htmlFor="timeline-from" className={labelClass}>First day (UTC)</label>
          <input
            id="timeline-from"
            type="date"
            value={period.from}
            onChange={(e) => change({ ...period, from: e.target.value })}
            className={fieldClass}
          />
        </div>
        <div>
          <label htmlFor="timeline-to" className={labelClass}>Last day (UTC)</label>
          <input
            id="timeline-to"
            type="date"
            value={period.to}
            onChange={(e) => change({ ...period, to: e.target.value })}
            className={fieldClass}
          />
        </div>
      </div>
      {!valid && <p className="text-[13px] text-danger-text">Choose the first and last day of the period.</p>}
      {valid && load.state === "loading" && <LoadingRows label="Loading the timeline" />}
      {load.state === "error" && <ErrorState title="Can't load the timeline" message={load.message} />}
      {load.state === "ready" && load.data.mappedChecks === 0 && (
        <p className="text-[13px] text-text-secondary">
          No checks are mapped to this control, so there is no daily status. Map checks on the Frameworks screen.
        </p>
      )}
      {load.state === "ready" && load.data.mappedChecks > 0 && (
        <div className="space-y-4">
          <p className="text-[14px] font-medium text-text-primary" data-testid="coverage-line">
            {load.data.coverage.line}
          </p>
          <Strip timeline={load.data} />
          <Legend timeline={load.data} />
          {(load.data.coverage.counts.unknown ?? 0) > 0 && (
            <p className="text-[12px] text-text-muted">
              Unknown (no run of a mapped tool): {rangesText(statusRanges(load.data.days, "unknown"))}. Days without a run
              are never counted as satisfied.
            </p>
          )}
          <div>
            <h4 className="mb-2 text-[13px] font-semibold text-text-primary">Check changes in the period</h4>
            <Changes timeline={load.data} />
          </div>
        </div>
      )}
    </section>
  );
}
