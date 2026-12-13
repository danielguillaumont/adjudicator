"use client";

import { AlertTriangle } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TableScroll } from "@/components/ui/table-scroll";
import { plainLabel } from "@/lib/branding";
import { listFrameworks } from "@/lib/frameworks";
import type { FrameworkSummary } from "@/lib/frameworks-format";
import { formatUtc, shortHash } from "@/lib/runs-format";
import { type WritList, exportWrit, listWrits } from "@/lib/writs";
import { defaultPeriod, periodDays, periodProblem, oscalPath, summaryPath } from "@/lib/writs-format";
import { now } from "@/lib/clock";
import { WriteGate } from "@/components/ui/write-gate";
import { SAMPLE_WRIT_URL, STATIC_DEMO } from "@/lib/demo-mode";

type Load = { state: "loading" } | { state: "ready"; frameworks: FrameworkSummary[]; writs: WritList } | { state: "error"; message: string };
type Submit = { state: "idle" } | { state: "working" } | { state: "done"; message: string } | { state: "error"; message: string };

const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";

function History({ list }: { list: WritList }) {
  if (list.writs.length === 0) {
    return <p className="text-[13px] text-text-secondary">No writ has been exported for this tenant yet.</p>;
  }
  return (
    <TableScroll label="Exported writs, newest first">
      <table className="w-full min-w-[720px] text-left text-[13px]">
        <thead>
          <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
            <th scope="col" className="px-4 font-medium">Exported</th>
            <th scope="col" className="px-4 font-medium">Framework</th>
            <th scope="col" className="px-4 font-medium">Period</th>
            <th scope="col" className="px-4 font-medium">Covers ledger</th>
            <th scope="col" className="px-4 font-medium">Manifest</th>
          </tr>
        </thead>
        <tbody>
          {list.writs.map((w) => (
            <tr key={w.ledgerSeq} className="border-b border-border-subtle align-top last:border-0">
              <td className="px-4 py-2.5 font-technical text-text-secondary">
                {formatUtc(w.createdAt)}
                <span className="block font-sans text-[12px] text-text-muted">{w.actor}</span>
              </td>
              <td className="px-4 py-2.5 text-text-primary">
                {w.frameworkName}
                {w.includesRaw && <span className="block text-[12px] text-warning-text">Includes raw output</span>}
              </td>
              <td className="px-4 py-2.5 font-technical text-text-secondary">
                {w.periodFrom} to {w.periodTo}
              </td>
              <td className="px-4 py-2.5 text-text-secondary">
                Entries 1 to {w.headSeq}
                <span className="block text-[12px] text-text-muted">Recorded as entry {w.ledgerSeq}</span>
              </td>
              <td className="px-4 py-2.5 font-technical text-text-muted" title={w.manifestSha256}>
                {shortHash(w.manifestSha256)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

function ExportForm({ frameworks, list, onExported }: { frameworks: FrameworkSummary[]; list: WritList; onExported: () => void }) {
  const [period, setPeriod] = useState(() => defaultPeriod(now()));
  const [framework, setFramework] = useState(() => frameworks.find((f) => f.key === "nist-csf-2")?.key ?? frameworks[0]?.key ?? "");
  const [includeRaw, setIncludeRaw] = useState(false);
  const [submit, setSubmit] = useState<Submit>({ state: "idle" });
  const problem = periodProblem(period.from, period.to, now());
  const days = periodDays(period.from, period.to);
  const tenantId = list.tenant?.id;

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (problem || !framework) return;
    setSubmit({ state: "working" });
    exportWrit({ tenantId, framework, periodFrom: period.from, periodTo: period.to, includeRaw })
      .then(({ blob, fileName }) => {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = fileName;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 10_000);
        setSubmit({ state: "done", message: `Downloaded ${fileName} and recorded the export in the ledger.` });
        onExported();
      })
      .catch((error: Error) => setSubmit({ state: "error", message: error.message }));
  }

  return (
    <WriteGate><form onSubmit={onSubmit} className="rounded-[10px] border border-border-subtle bg-surface p-5" aria-describedby="writ-help">
      <p id="writ-help" className="mb-4 max-w-[760px] text-[13px] text-text-secondary">
        A writ is a signed zip for one framework and period: a self-contained report, the redacted check results, attached
        documents, rulings, exceptions and the ledger chain, plus <code className="font-technical">verify.py</code> so an
        auditor can check it offline.
      </p>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-[1fr_170px_170px]">
        <div className="min-w-0">
          <label htmlFor="writ-framework" className={labelClass}>Framework</label>
          <select id="writ-framework" value={framework} onChange={(e) => setFramework(e.target.value)} className={fieldClass}>
            {frameworks.map((f) => (
              <option key={f.key} value={f.key}>{f.name}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="writ-from" className={labelClass}>First day (UTC)</label>
          <input id="writ-from" type="date" value={period.from} onChange={(e) => setPeriod({ ...period, from: e.target.value })} className={fieldClass} />
        </div>
        <div>
          <label htmlFor="writ-to" className={labelClass}>Last day (UTC)</label>
          <input id="writ-to" type="date" value={period.to} onChange={(e) => setPeriod({ ...period, to: e.target.value })} className={fieldClass} />
        </div>
      </div>
      <p className={`mt-2 text-[12px] ${problem ? "text-danger-text" : "text-text-muted"}`} aria-live="polite">
        {problem ?? `${days} days, ${period.from} to ${period.to} inclusive.`}
      </p>
      <label className="mt-4 flex items-start gap-2.5 text-[13px] text-text-primary">
        <input type="checkbox" checked={includeRaw} onChange={(e) => setIncludeRaw(e.target.checked)} className="mt-0.5 size-4 accent-[var(--gold)]" />
        <span>
          Include raw tool output
          <span className="block text-[12px] text-text-muted">Off by default. Only for auditors who need the original files.</span>
        </span>
      </label>
      {includeRaw && (
        <div className="mt-3 flex items-start gap-2.5 rounded-[7px] border border-warning-border bg-warning-surface p-3 text-[13px] text-warning-text" aria-live="polite">
          <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0" strokeWidth={1.8} />
          <span>
            Raw output is not redacted: it contains user names, object IDs and IP addresses. Share this writ only with people
            allowed to see them.
          </span>
        </div>
      )}
      <div className="mt-5 flex flex-wrap items-center gap-2.5">
        <Button type="submit" variant="primary" disabled={Boolean(problem) || !framework || submit.state === "working"}>
          {submit.state === "working" ? "Building the writ…" : "Download writ"}
        </Button>
        {!problem && framework && (
          <a
            href={STATIC_DEMO ? SAMPLE_WRIT_URL : summaryPath({ framework, from: period.from, to: period.to, tenantId })}
            target="_blank"
            rel="noopener noreferrer"
            className="text-[13px] text-gold underline underline-offset-2"
          >
            {STATIC_DEMO ? "See a published sample writ (opens a new tab)" : "Preview the summary (opens a new tab)"}
          </a>
        )}
        {!problem && framework && !STATIC_DEMO && (
          <span className="text-[13px] text-text-muted">
            OSCAL:{" "}
            <a
              href={oscalPath("assessment-results", { framework, from: period.from, to: period.to, tenantId })}
              download
              className="text-gold underline underline-offset-2"
            >
              Assessment Results
            </a>
            {" · "}
            <a
              href={oscalPath("poam", { framework, from: period.from, to: period.to, tenantId })}
              download
              className="text-gold underline underline-offset-2"
            >
              POA&amp;M
            </a>
          </span>
        )}
      </div>
      {submit.state === "done" && (
        <p role="status" className="mt-3 text-[13px] text-success-text">{submit.message}</p>
      )}
      {submit.state === "error" && (
        <div className="mt-3">
          <ErrorState title="No writ was exported" message={submit.message} />
        </div>
      )}
    </form></WriteGate>
  );
}

export default function WritsPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });

  const refresh = useCallback(() => {
    Promise.all([listFrameworks(), listWrits()])
      .then(([frameworks, writs]) => setLoad({ state: "ready", frameworks, writs }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);

  useEffect(refresh, [refresh]);

  return (
    <AppShell sectionLabel="Writs">
      <PageBody>
        <PageHeader
          eyebrow={`Evidence · ${plainLabel("Writ")}s`}
          title="Writs"
          description={
            load.state === "ready" && load.writs.tenant
              ? `${load.writs.tenant.displayName} · signed evidence packs for an audit period`
              : "Signed evidence packs (writs) for an audit period, verifiable offline."
          }
        />
        {load.state === "loading" && <LoadingRows label="Loading writs" />}
        {load.state === "error" && (
          <ErrorState title="Can't load writs" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {load.state === "ready" && !load.writs.tenant && (
          <EmptyState title="Nothing to export yet">
            <p>Import ScubaGear or Maester results first. A writ packs the evidence for one tenant.</p>
          </EmptyState>
        )}
        {load.state === "ready" && load.writs.tenant && (
          <div className="space-y-10">
            <section aria-labelledby="export-title">
              <SectionTitle>
                <span id="export-title">Export a writ (evidence pack)</span>
              </SectionTitle>
              <ExportForm frameworks={load.frameworks} list={load.writs} onExported={refresh} />
            </section>
            {load.writs.keyId && (
              <section aria-labelledby="key-title">
                <SectionTitle>
                  <span id="key-title">Signing key</span>
                </SectionTitle>
                <p className="text-[13px] text-text-secondary">
                  Key ID <span className="font-technical text-text-primary">{load.writs.keyId}</span>. Send it to your
                  auditor separately from the writ, so they can check it was signed by this ledger:
                </p>
                <p className="mt-2 font-technical text-[13px] text-text-primary break-all">
                  python verify.py writ.zip --key-id {load.writs.keyId}
                </p>
              </section>
            )}
            <section aria-labelledby="history-title">
              <SectionTitle aside="From the ledger">
                <span id="history-title">Exported writs</span>
              </SectionTitle>
              <History list={load.writs} />
            </section>
          </div>
        )}
      </PageBody>
    </AppShell>
  );
}
