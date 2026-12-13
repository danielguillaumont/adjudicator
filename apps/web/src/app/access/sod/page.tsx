"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { listSnapshots } from "@/lib/identity";
import { formatUtc } from "@/lib/runs-format";
import { type SodReport, getSod } from "@/lib/sod";
import { sodLine } from "@/lib/tier0-format";

type Load = { state: "loading" } | { state: "none" } | { state: "ready"; data: SodReport } | { state: "error"; message: string };
const card = "min-w-0 overflow-hidden rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px] [overflow-wrap:anywhere]";

export default function SodPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const refresh = useCallback(() => {
    listSnapshots()
      .then(async (list) => {
        const latest = list.snapshots[0];
        if (!latest) {
          setLoad({ state: "none" });
          return;
        }
        setLoad({ state: "ready", data: await getSod(latest.id) });
      })
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Separation of duties">
      <PageBody>
        <PageHeader
          eyebrow="Excommunicado · toxic combinations"
          title="Separation of duties"
          description="People who hold both sides of a combination that one person shouldn't have, such as assigning roles and controlling apps. Rules are data with sources; add your own in the data folder's sod/ directory."
        />
        {load.state === "loading" && <LoadingRows label="Checking separation of duties" />}
        {load.state === "error" && (
          <ErrorState title="Can't check separation of duties" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {load.state === "none" && (
          <EmptyState title="No identity snapshot yet">
            <p>Collect one with adj collect identity, or import a raw snapshot on the Snapshots screen.</p>
          </EmptyState>
        )}
        {data && (
          <>
            <p className="mb-4 text-[12px] text-text-muted">
              Snapshot of {formatUtc(data.takenAt)}. {sodLine(data.matches.length, data.rules.length)} Roles count at
              directory scope, active or eligible; groups count when nested.
            </p>
            <h2 className="mb-2 text-[14px] font-semibold">Conflicts</h2>
            {data.matches.length === 0 ? (
              <p className="mb-6 text-[13px] text-text-muted">No conflicts in this snapshot.</p>
            ) : (
              <ul className="mb-6 space-y-2">
                {data.matches.map((match) => (
                  <li key={`${match.ruleId}-${match.key}`} className={card}>
                    <p className="flex flex-wrap items-center gap-2">
                      <span className="min-w-0 font-semibold">{match.label}</span>
                      <span className={`min-w-0 max-w-full rounded-full border px-2 py-0.5 text-[12px] ${TONE_CLASSES.danger}`}>
                        {match.ruleId} · {match.ruleTitle}
                      </span>
                    </p>
                    <ul className="mt-2 space-y-1 text-[12px]">
                      {match.sides.map((side) => (
                        <li key={side.name}>
                          <span className="text-text-muted">{side.name}:</span> {side.via.join(", ")}
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
            )}
            <h2 className="mb-2 text-[14px] font-semibold">Rules</h2>
            <ul className="space-y-2">
              {data.rules.map((rule) => (
                <li key={rule.id} className={card}>
                  <p className="font-semibold">
                    {rule.id} · {rule.title}
                  </p>
                  <p className="mt-1 text-text-muted">{rule.why}</p>
                  <p className="mt-1 text-[12px]">
                    {rule.sides.map((side) => `${side.name} (${side.items.join(" or ")})`).join(" + ")}
                  </p>
                  <p className="mt-1 text-[12px] text-text-muted">
                    Sources:{" "}
                    {rule.sources.map((source, index) => (
                      <span key={source.url}>
                        {index > 0 && "; "}
                        <a href={source.url} className="text-gold underline underline-offset-2" rel="noreferrer" target="_blank">
                          {source.title}
                        </a>
                      </span>
                    ))}
                  </p>
                </li>
              ))}
            </ul>
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
