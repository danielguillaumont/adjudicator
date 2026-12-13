"use client";

import Link from "next/link";

import { SectionTitle } from "@/components/ui/page";
import { TONE_CLASSES } from "@/lib/dockets-format";
import type { ControlDocket, WitnessCheck } from "@/lib/dockets";
import { OUTCOME_LABELS, formatUtc } from "@/lib/runs-format";

const listClass = "divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]";
const tag = "inline-flex h-5 items-center rounded-full border px-1.5 text-[11px] font-medium leading-none";

function short(ref: string): string {
  return ref.split(":").slice(1).join(":") || ref;
}

function CheckLine({ check }: { check: WitnessCheck }) {
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2">
      <span className="min-w-0">
        <span className="font-technical text-text-primary">{short(check.checkRef)}</span>{" "}
        <span className="text-text-secondary">{check.title !== check.checkRef ? check.title : ""}</span>
        {!check.mapped && <span className={`${tag} ml-2 ${TONE_CLASSES.info}`}>Same setting, not mapped here</span>}
      </span>
      <span className={check.fresh ? "text-text-secondary" : "text-text-muted"}>
        {check.outcome ? OUTCOME_LABELS[check.outcome] : "No result"}
        {check.executedAt ? ` · ${formatUtc(check.executedAt)}` : ""}
        {check.executedAt && !check.fresh ? " (not fresh)" : ""}
        {check.runId && (
          <>
            {" · "}
            <Link href={`/runs?run=${check.runId}`} className="text-gold underline underline-offset-2">
              run
            </Link>
          </>
        )}
      </span>
    </li>
  );
}

/**
 * Which sources test this control, their latest results and freshness, and any
 * disagreement between them. Checks from other tools that test the same setting
 * (witness groups) are shown too, marked as not mapped here.
 */
export function WitnessesPanel({ docket }: { docket: ControlDocket }) {
  const sources = docket.witnesses ?? [];
  const disagreements = docket.disagreements ?? [];
  if (sources.length === 0) return null;
  return (
    <section aria-labelledby="witnesses-title">
      <SectionTitle aside="Fresh means within the control's window">
        <span id="witnesses-title">Witnesses (sources)</span>
      </SectionTitle>
      {disagreements.map((d) => (
        <div key={d.group} role="note" className={`mb-3 rounded-[10px] border px-4 py-3 text-[13px] ${TONE_CLASSES.danger}`}>
          <p className="font-semibold">Sources disagree on “{d.title}”</p>
          <ul className="mt-1 space-y-0.5">
            {d.failing.map((c) => (
              <li key={c.checkRef}>
                Failed: <span className="font-technical">{c.checkRef}</span>
                {c.executedAt ? ` on ${formatUtc(c.executedAt)}` : ""}
              </li>
            ))}
            {d.passing.map((c) => (
              <li key={c.checkRef}>
                Passed: <span className="font-technical">{c.checkRef}</span>
                {c.executedAt ? ` on ${formatUtc(c.executedAt)}` : ""}
              </li>
            ))}
          </ul>
          <p className="mt-1">Neither result takes precedence. Compare both runs.{d.note ? ` ${d.note}` : ""}</p>
        </div>
      ))}
      <div className="space-y-3">
        {sources.map((source) => (
          <div key={source.tool}>
            <h3 className="mb-1.5 text-[13px] font-semibold text-text-primary">
              {source.label}{" "}
              <span className="font-normal text-text-muted">
                · {source.latestAt ? `latest ${formatUtc(source.latestAt)}` : "no results yet"}
                {source.latestAt && !source.fresh ? " (not fresh)" : ""}
              </span>
            </h3>
            <ul className={listClass}>
              {source.checks.map((check) => (
                <CheckLine key={check.checkRef} check={check} />
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}
