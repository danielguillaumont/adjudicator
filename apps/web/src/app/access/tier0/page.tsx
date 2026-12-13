"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { STATIC_DEMO } from "@/lib/demo-mode";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { listSnapshots } from "@/lib/identity";
import { formatUtc } from "@/lib/runs-format";
import { type Tier0Path, type Tier0Report, getTier0, tier0CsvHref } from "@/lib/tier0";
import { KIND_LABELS, holdersLine } from "@/lib/tier0-format";

type Load = { state: "loading" } | { state: "none" } | { state: "ready"; data: Tier0Report } | { state: "error"; message: string };
const pill = "inline-flex items-center rounded-full border px-2 py-0.5 text-[12px]";

function Route({ path }: { path: Tier0Path }) {
  return (
    <ol className="mt-2 flex flex-wrap items-center gap-1.5 text-[12px]" aria-label={`Route for ${path.label}`}>
      <li className={`${pill} border-border bg-surface`}>{path.label}</li>
      {path.steps.map((step, index) => (
        <li key={`${index}-${step.to}`} className="flex items-center gap-1.5">
          <span className="text-text-muted">{step.relation} →</span>
          <span className={`${pill} border-border bg-surface`}>{step.to}</span>
        </li>
      ))}
      <li className={`${pill} ${TONE_CLASSES.danger}`}>{path.reason}</li>
    </ol>
  );
}

export default function Tier0Page() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const refresh = useCallback(() => {
    listSnapshots()
      .then(async (list) => {
        const latest = list.snapshots[0];
        if (!latest) {
          setLoad({ state: "none" });
          return;
        }
        setLoad({ state: "ready", data: await getTier0(latest.id) });
      })
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Paths to tier 0">
      <PageBody>
        <PageHeader
          eyebrow="Excommunicado · who can become a Global Administrator"
          title="Paths to tier 0"
          description="Everyone who holds a tier-0 role (Global Administrator, Privileged Role or Privileged Authentication Administrator) or an app permission as good as one, and everyone who can obtain one through groups, ownership or app control, with the shortest route."
          actions={
            data && data.holders > 0 && !STATIC_DEMO ? (
              <a href={tier0CsvHref(data.snapshotId)} className="text-[13px] text-gold underline underline-offset-2">
                Download CSV
              </a>
            ) : undefined
          }
        />
        {load.state === "loading" && <LoadingRows label="Working out paths to tier 0" />}
        {load.state === "error" && (
          <ErrorState title="Can't work out paths to tier 0" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {load.state === "none" && (
          <EmptyState title="No identity snapshot yet">
            <p>Collect one with adj collect identity, or import a raw snapshot on the Snapshots screen.</p>
          </EmptyState>
        )}
        {data && (
          <>
            <p className="mb-4 text-[12px] text-text-muted">
              Snapshot of {formatUtc(data.takenAt)}. {holdersLine(data.holders, data.direct)} Read-only analysis of the snapshot;
              Azure resource and on-premises paths aren&apos;t included.
            </p>
            <ul className="space-y-2">
              {data.paths.map((path) => (
                <li key={path.key} className="rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px]">
                  <p>
                    <span className="font-semibold">{path.label}</span>
                    <span className="text-text-muted"> · {KIND_LABELS[path.kind] ?? path.kind}</span>
                    <span className="text-text-muted"> · {path.direct ? "holds it directly" : `${path.steps.length} step${path.steps.length === 1 ? "" : "s"} away`}</span>
                  </p>
                  <Route path={path} />
                </li>
              ))}
            </ul>
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
