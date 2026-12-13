"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { STATIC_DEMO } from "@/lib/demo-mode";
import type { WitnessCheck } from "@/lib/dockets";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { OUTCOME_LABELS, formatUtc } from "@/lib/runs-format";
import { type DisagreementReport, disagreementsCsvHref, getDisagreements } from "@/lib/witnesses";

type Load = { state: "loading" } | { state: "ready"; data: DisagreementReport } | { state: "error"; message: string };

function Side({ label, checks }: { label: string; checks: WitnessCheck[] }) {
  return (
    <div>
      <dt className="text-[12px] font-medium">{label}</dt>
      <dd className="mt-1 space-y-1">
        {checks.map((c) => (
          <p key={c.checkRef}>
            <span className="font-technical">{c.checkRef}</span>
            {c.outcome ? ` · ${OUTCOME_LABELS[c.outcome]}` : ""}
            {c.executedAt ? ` · ${formatUtc(c.executedAt)}` : ""}
            {c.runId && (
              <>
                {" · "}
                <Link href={`/runs?run=${c.runId}`} className="underline underline-offset-2">
                  run
                </Link>
              </>
            )}
          </p>
        ))}
      </dd>
    </div>
  );
}

export default function WitnessesPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const refresh = useCallback(() => {
    getDisagreements()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Disagreements">
      <PageBody>
        <PageHeader
          eyebrow="Witnesses · where sources disagree"
          title="Disagreements"
          description="Settings that two tools test, where their fresh results disagree right now. Useful for finding scanner bugs, licence gaps and report-only policies. Neither result takes precedence."
          actions={
            data && data.rows.length > 0 && !STATIC_DEMO ? (
              <a href={disagreementsCsvHref()} className="text-[13px] text-gold underline underline-offset-2">
                Download CSV
              </a>
            ) : undefined
          }
        />
        {load.state === "loading" && <LoadingRows label="Loading disagreements" />}
        {load.state === "error" && (
          <ErrorState title="Can't load disagreements" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && (
          <p className="mb-4 text-[12px] text-text-muted">
            As of {formatUtc(data.at)}. {data.groups} settings are compared across tools; results older than {data.freshnessDays} days
            don&apos;t count. The groups and their sources are in <span className="font-technical">catalogs/witnesses/</span>.
          </p>
        )}
        {data && data.rows.length === 0 && (
          <EmptyState title="No disagreements">
            <p>Every setting tested by more than one tool has agreeing results, or only one tool has a fresh result.</p>
          </EmptyState>
        )}
        {data && data.rows.length > 0 && (
          <ul className="space-y-3">
            {data.rows.map((row) => (
              <li key={`${row.tenant.id}-${row.group}`} className={`rounded-[10px] border px-4 py-3 text-[13px] ${TONE_CLASSES.danger}`}>
                <p className="font-semibold">
                  {row.title} <span className="font-normal">· {row.tenant.displayName}</span>
                </p>
                <dl className="mt-2 grid gap-3 sm:grid-cols-2">
                  <Side label="Failed" checks={row.failing} />
                  <Side label="Passed" checks={row.passing} />
                </dl>
                {row.note && <p className="mt-2">{row.note}</p>}
              </li>
            ))}
          </ul>
        )}
      </PageBody>
    </AppShell>
  );
}
