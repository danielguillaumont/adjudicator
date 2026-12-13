"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { formatUtc } from "@/lib/runs-format";
import { type ConfigDrift, type ConfigDriftList, listDrifts } from "@/lib/tcm";
import {
  DRIFT_STATUS_HELP,
  DRIFT_STATUS_LABELS,
  type DriftStatus,
  durationText,
  propertyLine,
  resourceTypeLabel,
} from "@/lib/tcm-format";

type Load = { state: "loading" } | { state: "ready"; data: ConfigDriftList } | { state: "error"; message: string };

const STATUS_TONE: Record<DriftStatus, keyof typeof TONE_CLASSES> = {
  active: "danger",
  gone: "warning",
  fixed: "success",
};
const tag = "inline-flex h-5 items-center rounded-full border px-1.5 text-[11px] font-medium leading-none";
const listClass = "divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]";

function DriftRow({ drift }: { drift: ConfigDrift }) {
  const instance = Object.entries(drift.instanceRedacted)
    .filter(([, value]) => String(value) !== drift.resourceNameRedacted)
    .map(([key, value]) => `${key} ${String(value)}`)
    .join(", ");
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <span className="min-w-0">
          <span className="font-medium text-text-primary">{drift.resourceNameRedacted}</span>
          {instance && <span className="text-text-muted"> ({instance})</span>}{" "}
          <span className={`${tag} ml-1 ${TONE_CLASSES[STATUS_TONE[drift.status]]}`} title={DRIFT_STATUS_HELP[drift.status]}>
            {DRIFT_STATUS_LABELS[drift.status]}
          </span>
        </span>
        <span className="font-technical text-[12px] text-text-muted">{resourceTypeLabel(drift.resourceType)}</span>
      </div>
      <ul className="mt-1 space-y-0.5 text-text-secondary">
        {drift.propertiesRedacted.map((prop, index) => (
          <li key={index}>{propertyLine(prop)}</li>
        ))}
      </ul>
      <p className="mt-1 text-[12px] text-text-muted">
        First seen {formatUtc(drift.firstSeenAt)}
        {drift.resolvedAt ? ` · ended ${formatUtc(drift.resolvedAt)}` : ""} · {durationText(drift.firstSeenAt, drift.resolvedAt, drift.status)}
        {drift.monitorName ? ` · monitor: ${drift.monitorName}` : ""} ·{" "}
        <Link href={`/runs?run=${drift.lastRunId}`} className="text-gold underline underline-offset-2">
          latest collection
        </Link>
      </p>
    </li>
  );
}

function DriftScreen() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const reload = useCallback(() => {
    listDrifts()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(() => {
    reload();
  }, [reload]);

  return (
    <PageBody>
      <PageHeader
        eyebrow="Evidence · Microsoft TCM"
        title="Configuration drift"
        description="What Microsoft Tenant Configuration Management (TCM) reported as different from your baselines, kept for good. Microsoft deletes a fixed drift after 30 days and wipes a monitor's drifts when its baseline changes; this record doesn't."
      />
      {load.state === "loading" && <LoadingRows label="Loading configuration drift" />}
      {load.state === "error" && (
        <ErrorState title="Can't load configuration drift" message={load.message} action={<Button onClick={reload}>Try again</Button>} />
      )}
      {load.state === "ready" && load.data.monitors.length === 0 && (
        <EmptyState title="No TCM collections yet">
          <p>
            Collect Microsoft TCM monitors and drifts with <span className="font-technical">adj collect tcm</span> (read-only;
            setup in <span className="font-technical">docs/tcm.md</span>), or load the demo with{" "}
            <span className="font-technical">adj demo seed</span>.
          </p>
        </EmptyState>
      )}
      {load.state === "ready" && load.data.monitors.length > 0 && (
        <div className="space-y-8">
          <p className="text-[13px] text-text-secondary">
            {load.data.tenant?.displayName}: {load.data.counts.active ?? 0} active · {load.data.counts.gone ?? 0} no longer reported ·{" "}
            {load.data.counts.fixed ?? 0} fixed
          </p>
          {(["active", "gone", "fixed"] as DriftStatus[]).map((status) => {
            const rows = load.data.drifts.filter((d) => d.status === status);
            if (rows.length === 0) return null;
            return (
              <section key={status} aria-labelledby={`drift-${status}`}>
                <SectionTitle aside={DRIFT_STATUS_HELP[status]}>
                  <span id={`drift-${status}`}>{DRIFT_STATUS_LABELS[status]}</span>
                </SectionTitle>
                <ul className={listClass}>
                  {rows.map((drift) => (
                    <DriftRow key={drift.id} drift={drift} />
                  ))}
                </ul>
              </section>
            );
          })}
          <section aria-labelledby="monitors-title">
            <SectionTitle aside="As last collected. A baseline change is recorded in the ledger.">
              <span id="monitors-title">Monitors</span>
            </SectionTitle>
            <ul className={listClass}>
              {load.data.monitors.map((monitor) => (
                <li key={monitor.monitorUid} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
                  <span className="font-medium text-text-primary">
                    {monitor.displayName}{" "}
                    {monitor.status !== "active" && <span className={`${tag} ml-1 ${TONE_CLASSES.neutral}`}>Inactive</span>}
                  </span>
                  <span className="text-text-secondary">
                    {monitor.baselineChangedAt ? `Baseline changed ${formatUtc(monitor.baselineChangedAt)}` : "Baseline unchanged"} · last
                    collected {formatUtc(monitor.lastSeenAt)}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
    </PageBody>
  );
}

export default function DriftPage() {
  return (
    <AppShell sectionLabel="Evidence">
      <DriftScreen />
    </AppShell>
  );
}
