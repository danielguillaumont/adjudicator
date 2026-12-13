"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { listSnapshots } from "@/lib/identity";
import { formatUtc } from "@/lib/runs-format";
import { type WorkloadList, getWorkloads } from "@/lib/workloads";
import { LEVEL_META, LEVEL_ORDER, TIER_LABELS, type WorkloadLevel, levelCounts } from "@/lib/workloads-format";

type Load = { state: "loading" } | { state: "none" } | { state: "ready"; data: WorkloadList } | { state: "error"; message: string };
const chip = "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border px-2 text-[12px] font-medium leading-none";

function LevelChip({ level }: { level: WorkloadLevel }) {
  const meta = LEVEL_META[level];
  return (
    <span className={`${chip} ${TONE_CLASSES[meta.tone]}`}>
      <span aria-hidden="true">{meta.icon}</span>
      {meta.label}
    </span>
  );
}

export default function WorkloadsPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [filter, setFilter] = useState<WorkloadLevel | "all">("all");
  const refresh = useCallback(() => {
    listSnapshots()
      .then(async (list) => {
        const latest = list.snapshots[0];
        if (!latest) {
          setLoad({ state: "none" });
          return;
        }
        setLoad({ state: "ready", data: await getWorkloads(latest.id) });
      })
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;
  const shown = data ? data.workloads.filter((w) => filter === "all" || w.level === filter) : [];

  return (
    <AppShell sectionLabel="Workload identities">
      <PageBody>
        <PageHeader
          eyebrow="Excommunicado · apps and service principals"
          title="Workload identities"
          description="Every app and service principal from the latest identity snapshot, with a named risk level and the reasons for it. Apps that hold permissions as good as Global Administrator come first."
        />
        {load.state === "loading" && <LoadingRows label="Loading workload identities" />}
        {load.state === "error" && (
          <ErrorState title="Can't load workload identities" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {load.state === "none" && (
          <EmptyState title="No identity snapshot yet">
            <p>Collect one with adj collect identity, or import a raw snapshot on the Snapshots screen.</p>
          </EmptyState>
        )}
        {data && (
          <>
            <p className="mb-3 text-[12px] text-text-muted">
              Snapshot of {formatUtc(data.takenAt)}: {levelCounts(data.counts)}. Whether an app is still used is unknown, because
              service principal sign-ins aren&apos;t collected.
            </p>
            <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Filter by level">
              {(["all", ...LEVEL_ORDER] as const).map((level) => (
                <Button key={level} aria-pressed={filter === level} onClick={() => setFilter(level)}>
                  {level === "all" ? `All (${data.workloads.length})` : `${LEVEL_META[level].label} (${data.counts[level]})`}
                </Button>
              ))}
            </div>
            {shown.length === 0 && <p className="text-[13px] text-text-muted">Nothing at this level.</p>}
            <ul className="space-y-2">
              {shown.map((w) => (
                <li key={w.key} className="rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px]">
                  <div className="flex flex-wrap items-center gap-2">
                    <LevelChip level={w.level} />
                    <span className="font-semibold">{w.label}</span>
                    <span className="text-[12px] text-text-muted">{TIER_LABELS[w.tier]}</span>
                  </div>
                  {w.findings.length > 0 && (
                    <ul className="mt-2 list-disc space-y-0.5 pl-5">
                      {w.findings.map((f) => (
                        <li key={f.code}>{f.message}</li>
                      ))}
                    </ul>
                  )}
                  {w.permissions.length > 0 && (
                    <p className="mt-2 font-technical text-[12px] text-text-muted">{w.permissions.join(" · ")}</p>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
