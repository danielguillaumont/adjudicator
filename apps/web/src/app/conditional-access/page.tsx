"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { STATE_TONES, stateCounts } from "@/lib/ca-format";
import { type CaOverview, getCa } from "@/lib/ca";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { formatUtc } from "@/lib/runs-format";

type Load = { state: "loading" } | { state: "ready"; data: CaOverview } | { state: "error"; message: string };
const card = "min-w-0 rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px] [overflow-wrap:anywhere]";

export default function ConditionalAccessPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [snapshotId, setSnapshotId] = useState<string | undefined>(undefined);
  const refresh = useCallback(() => {
    getCa(snapshotId)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [snapshotId]);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Conditional Access">
      <PageBody>
        <PageHeader
          eyebrow="Evidence · Microsoft Entra Conditional Access"
          title="Conditional Access"
          description="Every policy in plain English, as it stood on each snapshot, and every change between them. Collected read-only with adj collect ca; stored signed in the ledger."
        />
        {load.state === "loading" && <LoadingRows label="Loading Conditional Access" />}
        {load.state === "error" && (
          <ErrorState title="Can't load Conditional Access" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && !data.current && (
          <EmptyState title="No Conditional Access snapshot yet">
            <p>Collect one with adj collect ca (it needs the read-only Policy.Read.All permission; see the Graph permissions doc).</p>
          </EmptyState>
        )}
        {data && data.current && (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-3 text-[13px]">
              <label className="flex flex-wrap items-center gap-2">
                <span className="text-text-secondary">Snapshot</span>
                <select
                  value={data.current.id}
                  onChange={(event) => setSnapshotId(event.target.value)}
                  className="h-8 max-w-full rounded-[7px] border border-border bg-surface px-2 text-[13px] text-text-primary"
                >
                  {data.snapshots.map((s) => (
                    <option key={s.id} value={s.id}>
                      {formatUtc(s.takenAt)} · {s.policyCount} policies
                    </option>
                  ))}
                </select>
              </label>
              <span className="text-text-muted">{stateCounts(data.policies.map((p) => p.stateLabel))}</span>
            </div>
            <ul className="mb-8 space-y-2">
              {data.policies.map((policy) => (
                <li key={policy.id} className={card}>
                  <p className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{policy.name}</span>
                    <span className={`rounded-full border px-2 py-0.5 text-[12px] ${TONE_CLASSES[STATE_TONES[policy.stateLabel] ?? "neutral"]}`}>
                      {policy.stateLabel}
                    </span>
                  </p>
                  <p className="mt-1 text-text-secondary">{policy.text}</p>
                </li>
              ))}
            </ul>
            <h2 className="mb-2 text-[15px] font-semibold">Changes</h2>
            {data.changes.length === 0 ? (
              <p className="text-[13px] text-text-secondary">No changes between the snapshots collected so far.</p>
            ) : (
              <ol className="space-y-2">
                {data.changes.map((change, index) => (
                  <li key={`${change.snapshotId}-${change.policy}-${index}`} className={card}>
                    <p className="text-[12px] text-text-muted">Seen in the snapshot of {formatUtc(change.at)}</p>
                    <p className="font-semibold">{change.policy}</p>
                    <ul className="mt-1 list-disc pl-5 text-text-secondary">
                      {change.lines.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ol>
            )}
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
