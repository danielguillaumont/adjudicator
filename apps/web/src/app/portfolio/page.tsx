"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { STATUS_META, TONE_CLASSES } from "@/lib/dockets-format";
import { ageText } from "@/lib/overview-format";
import { type Portfolio, type PortfolioRow, getPortfolio } from "@/lib/portfolio";
import { TOOLS, formatUtc } from "@/lib/runs-format";
import { TENANT_URL_PARAM } from "@/lib/tenant-scope";
import { openTenant } from "@/lib/tenant-selection";

type Load = { state: "loading" } | { state: "ready"; data: Portfolio } | { state: "error"; message: string };

const STATUSES = ["failing", "conflicting", "partial", "stale", "no_evidence", "excepted", "satisfied"] as const;
const tag = "inline-flex h-5 items-center gap-1 rounded-full border px-1.5 text-[11px] font-medium leading-none";
const fieldClass = "mt-1.5 block h-9 rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";

function StatusCounts({ counts }: { counts: Record<string, number> | undefined }) {
  if (!counts) return <span className="text-text-muted">No controls</span>;
  const shown = STATUSES.filter((s) => (counts[s] ?? 0) > 0);
  if (shown.length === 0) return <span className="text-text-muted">No controls</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {shown.map((s) => (
        <span key={s} className={`${tag} ${TONE_CLASSES[STATUS_META[s].tone]}`}>
          <span aria-hidden="true">{STATUS_META[s].icon}</span>
          {counts[s]} {STATUS_META[s].label}
        </span>
      ))}
    </span>
  );
}

function TenantCard({
  row,
  framework,
  at,
  quietDays,
}: {
  row: PortfolioRow;
  framework: string;
  at: string;
  quietDays: number;
}) {
  const open = `/?${TENANT_URL_PARAM}=${row.tenant.id}`;
  return (
    <li className="rounded-[10px] border border-border-subtle bg-surface px-4 py-4 text-[13px]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 className="text-[15px] font-semibold text-text-primary">
          {row.tenant.displayName} <span className="font-normal text-text-muted">· {row.tenant.primaryDomain}</span>
        </h2>
        <Link
          href={open}
          onClick={(event) => {
            event.preventDefault();
            openTenant(row.tenant.id, "/");
          }}
          className="text-gold underline underline-offset-2"
        >
          Open this tenant
        </Link>
      </div>
      {row.attention.length > 0 ? (
        <ul className={`mt-2 space-y-0.5 rounded-[8px] border px-3 py-2 ${TONE_CLASSES.warning}`} aria-label={`${row.tenant.displayName}: needs attention`}>
          {row.attention.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-text-secondary">Nothing needs attention.</p>
      )}
      <dl className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="sm:col-span-2">
          <dt className="text-[12px] text-text-muted">Controls</dt>
          <dd className="mt-1">
            <StatusCounts counts={row.frameworks[framework]} />
          </dd>
        </div>
        <div>
          <dt className="text-[12px] text-text-muted">Configuration drift</dt>
          <dd className="mt-1 text-text-secondary">
            {row.activeDrift === null ? "Unknown: no TCM collection" : `${row.activeDrift} active`}
          </dd>
        </div>
        <div>
          <dt className="text-[12px] text-text-muted">Privileged access</dt>
          <dd className="mt-1 text-text-secondary">
            {row.privilegedUnreviewed === null ? "Unknown: no identity snapshot" : `${row.privilegedUnreviewed} unreviewed`}
          </dd>
        </div>
        <div className="sm:col-span-2 lg:col-span-3">
          <dt className="text-[12px] text-text-muted">Last collection</dt>
          <dd className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-text-secondary">
            {row.sources.map((s) => (
              <span key={s.tool} className={s.quiet ? "text-warning-text" : undefined}>
                {TOOLS[s.tool]?.label ?? s.tool}: {s.lastRunAt ? ageText(s.lastRunAt, at) : "never"}
                {s.quiet && <span className="sr-only"> (no collection in over {quietDays} days)</span>}
              </span>
            ))}
          </dd>
        </div>
        <div>
          <dt className="text-[12px] text-text-muted">Last writ</dt>
          <dd className="mt-1 text-text-secondary">{row.lastWritAt ? formatUtc(row.lastWritAt) : "None yet"}</dd>
        </div>
      </dl>
    </li>
  );
}

export default function PortfolioPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [framework, setFramework] = useState<string | null>(null);
  const refresh = useCallback(() => {
    getPortfolio()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);

  const data = load.state === "ready" ? load.data : null;
  const chosen = framework ?? data?.frameworks.find((f) => f.key === "nist-csf-2")?.key ?? data?.frameworks[0]?.key ?? "";

  return (
    <AppShell sectionLabel="Portfolio">
      <PageBody>
        <PageHeader
          eyebrow="Portfolio · every tenant"
          title="Portfolio"
          description="Every tenant on one screen, the ones that need attention first. Counts of named statuses, never a score."
          actions={
            data && data.frameworks.length > 0 ? (
              <label className="text-[12px] text-text-secondary">
                Framework
                <select value={chosen} onChange={(event) => setFramework(event.target.value)} className={fieldClass}>
                  {data.frameworks.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.name}
                    </option>
                  ))}
                </select>
              </label>
            ) : undefined
          }
        />
        {load.state === "loading" && <LoadingRows label="Loading the portfolio" />}
        {load.state === "error" && (
          <ErrorState title="Can't load the portfolio" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && data.tenants.length === 0 && (
          <EmptyState title="No tenants yet">
            <p>
              Import a ScubaGear, Maester or Prowler run to add a tenant, or load the demo with{" "}
              <span className="font-technical">adj demo seed</span>.
            </p>
          </EmptyState>
        )}
        {data && data.tenants.length > 0 && (
          <>
            <p className="mb-4 text-[12px] text-text-muted">
              As of {formatUtc(data.at)}. A source is flagged when it hasn&apos;t collected for over {data.quietDays} days.
            </p>
            <ul className="space-y-4">
              {data.tenants.map((row) => (
                <TenantCard
                  key={row.tenant.id}
                  row={row}
                  framework={chosen}
                  at={data.at}
                  quietDays={data.quietDays}
                />
              ))}
            </ul>
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
