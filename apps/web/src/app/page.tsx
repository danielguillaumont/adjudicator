"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { StatusChip } from "@/components/ui/status-chip";
import { TableScroll } from "@/components/ui/table-scroll";
import { PRODUCT_NAME } from "@/lib/branding";
import { type ControlStatus, utcDay } from "@/lib/dockets-format";
import { type Overview, getOverview } from "@/lib/overview";
import { accessLine, ageText, collectionLine, postureLine } from "@/lib/overview-format";
import { OUTCOME_LABELS, TOOLS, formatUtc, outcomeSummary } from "@/lib/runs-format";

type Load = { state: "loading" } | { state: "ready"; data: Overview } | { state: "error"; message: string };

const STATUSES: ControlStatus[] = ["failing", "partial", "no_evidence", "excepted", "satisfied"];
const linkClass = "text-gold underline-offset-2 hover:underline";

function Empty() {
  return (
    <EmptyState
      title="No evidence yet"
      action={
        <LinkButton href="/import" variant="primary">
          Import results
        </LinkButton>
      }
    >
      <p>
        {PRODUCT_NAME} builds a tamper-evident history from ScubaGear and Maester results. Nothing has been imported for
        any tenant yet.
      </p>
      <p className="mt-2">
        To explore with fictional data, restart with <code className="font-technical text-text-primary">ADJ_DEMO=1</code>.
      </p>
    </EmptyState>
  );
}

function Frameworks({ data }: { data: Overview }) {
  return (
    <section aria-labelledby="posture-title">
      <SectionTitle aside="Controls per status. No score.">
        <span id="posture-title">Posture by framework</span>
      </SectionTitle>
      <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.frameworks.map((f) => (
          <li key={f.key} className="rounded-[10px] border border-border-subtle bg-surface p-4">
            <h3 className="text-[14px] font-semibold text-text-primary">
              <Link href={`/dockets?framework=${f.key}`} className="hover:underline underline-offset-2">
                {f.name}
              </Link>
            </h3>
            <p className="mt-0.5 text-[12px] text-text-muted">
              {f.controlCount} controls · {postureLine(f.counts)}
            </p>
            <ul className="mt-3 flex flex-wrap gap-1.5" aria-label={`${f.name} status counts`}>
              {STATUSES.filter((s) => (f.counts[s] ?? 0) > 0).map((s) => (
                <li key={s}>
                  <Link
                    href={`/dockets?framework=${f.key}&status=${s}`}
                    className="inline-flex items-center gap-1.5 rounded-full focus-visible:outline-offset-2"
                  >
                    <StatusChip status={s} />
                    <span className="text-[12px] font-medium text-text-primary">{f.counts[s]}</span>
                  </Link>
                </li>
              ))}
              {(f.counts.stale ?? 0) > 0 && (
                <li>
                  <Link href={`/dockets?framework=${f.key}&status=stale`} className="inline-flex items-center gap-1.5 rounded-full">
                    <StatusChip status="stale" />
                    <span className="text-[12px] font-medium text-text-primary">{f.counts.stale}</span>
                  </Link>
                </li>
              )}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Collection({ data }: { data: Overview }) {
  return (
    <section aria-labelledby="collection-title">
      <SectionTitle aside="Days without a run are unknown, never passing.">
        <span id="collection-title">Latest runs</span>
      </SectionTitle>
      <ul className="grid gap-3 md:grid-cols-2">
        {data.tools.map((t) => (
          <li key={t.tool} className="rounded-[10px] border border-border-subtle bg-surface p-4 text-[13px]">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-[14px] font-semibold text-text-primary">{TOOLS[t.tool].label}</h3>
              <span className="text-[12px] text-text-muted">{t.toolVersion ? `version ${t.toolVersion}` : "no runs"}</span>
            </div>
            {t.latestRunId && t.latestExecutedAt ? (
              <>
                <p className="mt-2 text-text-primary">
                  <Link href={`/runs?run=${t.latestRunId}`} className={linkClass}>
                    {formatUtc(t.latestExecutedAt)}
                  </Link>{" "}
                  <span className="text-text-muted">({ageText(t.latestExecutedAt, data.at)})</span>
                </p>
                <p className="mt-1 text-text-secondary">{outcomeSummary(t.outcomeCounts)}</p>
              </>
            ) : (
              <p className="mt-2 text-text-secondary">No {TOOLS[t.tool].label} run imported yet.</p>
            )}
            <p className={`mt-1 ${t.daysUnknown > 0 && t.tool === "maester" ? "text-warning-text" : "text-text-muted"}`}>
              {collectionLine(t.daysCollected, t.windowDays)}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Drift({ data }: { data: Overview }) {
  return (
    <section aria-labelledby="drift-title">
      <SectionTitle aside={`Last ${data.windowDays} days`}>
        <span id="drift-title">Recent drift</span>
      </SectionTitle>
      {data.drift.length === 0 ? (
        <p className="text-[13px] text-text-secondary">No check changed its result between runs in this period.</p>
      ) : (
        <TableScroll label="Recent drift table">
          <table className="w-full min-w-[620px] text-left text-[13px]">
            <thead>
              <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
                <th scope="col" className="w-28 px-4 font-medium">Day</th>
                <th scope="col" className="px-4 font-medium">Check</th>
                <th scope="col" className="w-48 px-4 font-medium">Change</th>
              </tr>
            </thead>
            <tbody>
              {data.drift.map((d) => (
                <tr key={`${d.runId}-${d.checkRef}`} className="border-b border-border-subtle align-top last:border-0">
                  <td className="px-4 py-2.5 font-technical text-text-secondary">
                    <Link href={`/runs?run=${d.runId}`} className={linkClass}>
                      {utcDay(d.executedAt)}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5">
                    <span className="font-technical text-text-primary">{d.checkRef}</span>
                    <span className="block text-text-secondary">{d.title}</span>
                  </td>
                  <td className={`px-4 py-2.5 ${d.regression ? "text-danger-text" : "text-success-text"}`}>
                    {OUTCOME_LABELS[d.before]} → {OUTCOME_LABELS[d.after]}
                    <span className="sr-only">{d.regression ? " (got worse)" : " (improved)"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
    </section>
  );
}

function Attention({ data }: { data: Overview }) {
  const empty = data.staleRulings.length === 0 && data.exceptions.length === 0;
  return (
    <section aria-labelledby="attention-title">
      <SectionTitle>
        <span id="attention-title">Rulings and exceptions to look at</span>
      </SectionTitle>
      {empty && (
        <p className="text-[13px] text-text-secondary">
          No stale rulings (attestations), and no exception expires in the next 30 days.
        </p>
      )}
      <ul className="space-y-2 text-[13px]">
        {data.staleRulings.map((r) => (
          <li key={`${r.framework}-${r.controlRef}`} className="rounded-[10px] border border-border-subtle bg-surface p-4">
            <span className="font-semibold text-text-primary">Stale ruling: </span>
            <Link href={`/dockets?framework=${r.framework}&control=${encodeURIComponent(r.controlRef)}`} className={linkClass}>
              {r.frameworkName} {r.controlRef}
            </Link>
            <span className="block text-warning-text">{r.reasons.join(" ")}</span>
          </li>
        ))}
        {data.exceptions.map((e) => (
          <li key={e.id} className="rounded-[10px] border border-border-subtle bg-surface p-4">
            <span className="font-semibold text-text-primary">
              {e.state === "active" ? `Exception expires ${utcDay(e.expiresAt)}: ` : `Exception expired ${utcDay(e.expiresAt)}: `}
            </span>
            <Link href={`/dockets?framework=${e.framework}&control=${encodeURIComponent(e.controlRef)}`} className={linkClass}>
              {e.frameworkName} {e.controlRef}
            </Link>
            <span className="block text-text-secondary">Owner {e.ownerName}. {e.state === "expired" ? "The control is back to its own status." : "Renew it or fix the control before then."}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function AccessReviews({ data }: { data: Overview }) {
  const access = data.access;
  if (!access) return null;
  const open = access.openCampaigns - access.overdueCampaigns;
  return (
    <section aria-labelledby="access-title">
      <SectionTitle aside="Excommunicado">
        <span id="access-title">Access reviews</span>
      </SectionTitle>
      <div className="rounded-[10px] border border-border-subtle bg-surface p-4 text-[13px]">
        <p className={`text-[14px] font-semibold ${access.privilegedUnreviewed > 0 ? "text-warning-text" : "text-text-primary"}`} data-testid="access-summary">
          {access.summary}
        </p>
        <p className="mt-1 text-text-secondary">{accessLine(access)}</p>
        <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
          <Link href="/access/campaigns" className={linkClass}>
            Review coverage and campaigns
          </Link>
          {open > 0 || access.overdueCampaigns > 0 ? (
            <span className={access.overdueCampaigns > 0 ? "text-warning-text" : "text-text-muted"}>
              {open} open{access.overdueCampaigns > 0 ? `, ${access.overdueCampaigns} overdue` : ""}
            </span>
          ) : null}
        </p>
      </div>
    </section>
  );
}

export default function OverviewPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [tenantId, setTenantId] = useState<string | undefined>(undefined);

  const refresh = useCallback(() => {
    getOverview(tenantId)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [tenantId]);

  useEffect(refresh, [refresh]);

  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Overview">
      <PageBody>
        <PageHeader
          eyebrow="Overview"
          title="Security evidence for Microsoft 365"
          description={
            data?.tenant
              ? `${data.tenant.displayName} · ${data.tenant.primaryDomain} · as of ${formatUtc(data.at)}`
              : "Every imported check result is kept, hashed and mapped to the controls an auditor asks about."
          }
          actions={
            data && data.tenants.length > 1 ? (
              <label className="text-[12px] text-text-secondary">
                Tenant
                <select
                  value={data.tenant?.id ?? ""}
                  onChange={(event) => {
                    setLoad({ state: "loading" });
                    setTenantId(event.target.value);
                  }}
                  className="mt-1.5 block h-9 rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary"
                >
                  {data.tenants.map((t) => (
                    <option key={t.id} value={t.id}>{t.displayName}</option>
                  ))}
                </select>
              </label>
            ) : undefined
          }
        />
        {load.state === "loading" && <LoadingRows label="Loading the overview" />}
        {load.state === "error" && (
          <ErrorState title="Cannot load the Overview" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && !data.tenant && <Empty />}
        {data?.tenant && (
          <div className="space-y-10">
            <Frameworks data={data} />
            <Collection data={data} />
            <Drift data={data} />
            <AccessReviews data={data} />
            <Attention data={data} />
          </div>
        )}
      </PageBody>
    </AppShell>
  );
}
