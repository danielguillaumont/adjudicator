"use client";

import { FileUp, Gavel, ShieldOff } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { TimelinePanel } from "@/components/dockets/timeline-panel";
import { WitnessesPanel } from "@/components/dockets/witnesses-panel";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { ReviewChip, StatusChip } from "@/components/ui/status-chip";
import { TableScroll } from "@/components/ui/table-scroll";
import {
  type ControlDocket,
  type DocketCheck,
  type DocketSummary,
  type DocketWrite,
  addException,
  getControlDocket,
  getDocketSummary,
  recordRuling,
  uploadEvidence,
} from "@/lib/dockets";
import {
  DECISION_LABELS,
  FILTER_ORDER,
  type RulingDecision,
  type StatusFilter,
  asOf,
  checkCoverage,
  evidenceProblem,
  exceptionProblem,
  expiryFromDate,
  filterControls,
  filterCount,
  filterLabel,
  EVIDENCE_KIND_LABELS,
  formatBytes,
  rulingProblem,
  utcDay,
} from "@/lib/dockets-format";
import { listFrameworks } from "@/lib/frameworks";
import type { FrameworkSummary } from "@/lib/frameworks-format";
import { OUTCOME_LABELS, type Outcome, formatUtc, shortHash } from "@/lib/runs-format";
import { now } from "@/lib/clock";
import { WriteGate } from "@/components/ui/write-gate";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };

const fieldClass =
  "mt-1.5 block w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";

const OUTCOME_TONE: Record<Outcome, string> = {
  pass: "bg-success",
  not_applicable: "bg-neutral-status",
  fail: "bg-danger",
  warn: "bg-warning",
  manual: "bg-warning",
  error: "bg-warning",
  skipped: "bg-neutral-status",
};

function Reasons({ items, tone = "text-text-secondary" }: { items: string[]; tone?: string }) {
  if (items.length === 0) return null;
  return (
    <ul className={`mt-2 space-y-1 text-[13px] leading-[19px] ${tone}`}>
      {items.map((reason) => (
        <li key={reason}>{reason}</li>
      ))}
    </ul>
  );
}

function History({ check }: { check: DocketCheck }) {
  if (check.history.length === 0) return <span className="text-[12px] text-text-muted">No runs yet</span>;
  const oldestFirst = [...check.history].reverse();
  return (
    <div>
      <ol className="flex flex-wrap gap-[3px]" aria-label={`Last ${check.history.length} results for ${check.checkRef}`}>
        {oldestFirst.map((h) => (
          <li
            key={h.runId}
            title={`${utcDay(h.executedAt)}: ${OUTCOME_LABELS[h.outcome]}`}
            className={`h-3.5 w-2 rounded-[2px] ${OUTCOME_TONE[h.outcome]}`}
          >
            <span className="sr-only">
              {utcDay(h.executedAt)} {OUTCOME_LABELS[h.outcome]}
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-1 text-[11px] text-text-muted">
        {utcDay(oldestFirst[0].executedAt)} → {utcDay(oldestFirst[oldestFirst.length - 1].executedAt)}
      </p>
    </div>
  );
}

function ChecksTable({ docket }: { docket: ControlDocket }) {
  if (docket.checks.length === 0) {
    return (
      <p className="text-[13px] text-text-secondary">
        No approved check mapping. Map a check on the{" "}
        <Link href="/frameworks" className="text-gold underline-offset-2 hover:underline">
          Frameworks
        </Link>{" "}
        screen, or attach manual evidence below.
      </p>
    );
  }
  return (
    <TableScroll label="Mapped check results">
      <table className="w-full min-w-[640px] text-left text-[13px]">
        <thead>
          <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
            <th scope="col" className="px-4 font-medium">Check</th>
            <th scope="col" className="w-32 px-4 font-medium">Latest</th>
            <th scope="col" className="w-[38%] px-4 font-medium">Run history</th>
          </tr>
        </thead>
        <tbody>
          {docket.checks.map((check) => (
            <tr key={check.checkRef} className="border-b border-border-subtle align-top last:border-0">
              <td className="px-4 py-2.5">
                <span className="font-technical text-text-primary">{check.checkRef}</span>
                <span className="block text-text-secondary">{check.title}</span>
                {check.override && (
                  <span className="block text-[12px] text-text-muted">
                    Owner override ({check.override}); the tool said {check.originalOutcome ?? "unknown"}.
                  </span>
                )}
              </td>
              <td className="px-4 py-2.5">
                {check.outcome ? (
                  <>
                    <span className="font-medium text-text-primary">{OUTCOME_LABELS[check.outcome]}</span>
                    {check.executedAt && (
                      <span className="block text-[12px] text-text-muted">{utcDay(check.executedAt)}</span>
                    )}
                  </>
                ) : (
                  <span className="text-text-muted">No result</span>
                )}
              </td>
              <td className="px-4 py-2.5">
                <History check={check} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="border-t border-border-subtle px-4 py-2 text-[12px] text-text-muted">
        One mark per run, oldest first (last 30). Days without a run are unknown, never counted as passing.
      </p>
    </TableScroll>
  );
}

function useWrite(onDone: (result: DocketWrite) => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(
    async (action: () => Promise<DocketWrite>) => {
      setBusy(true);
      setError(null);
      try {
        onDone(await action());
        return true;
      } catch (failure) {
        setError((failure as Error).message);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [onDone],
  );
  return { busy, error, setError, run };
}

function RulingPanel({ docket, onDone, readOnly }: { docket: ControlDocket; onDone: (r: DocketWrite) => void; readOnly: boolean }) {
  const [decision, setDecision] = useState<RulingDecision>("effective");
  const [note, setNote] = useState("");
  const [freshness, setFreshness] = useState("90");
  const write = useWrite(onDone);
  const ruling = docket.ruling;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const freshnessDays = Number(freshness);
    const problem = rulingProblem({ note, freshnessDays });
    if (problem) return write.setError(problem);
    const ok = await write.run(() =>
      recordRuling(docket.framework, docket.ref, { tenantId: docket.tenantId, decision, note, freshnessDays }),
    );
    if (ok) setNote("");
  }

  return (
    <section aria-labelledby="ruling-title">
      <SectionTitle aside="Ruling = attestation">
        <span id="ruling-title">Ruling</span>
      </SectionTitle>
      {ruling ? (
        <div className="rounded-[10px] border border-border-subtle bg-surface p-4 text-[13px]">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-text-primary">{DECISION_LABELS[ruling.decision]}</span>
            {ruling.reviewStatus && <ReviewChip status={ruling.reviewStatus} />}
          </div>
          <p className="mt-2 whitespace-pre-line text-text-secondary">{ruling.note}</p>
          <p className="mt-2 text-[12px] text-text-muted">
            {ruling.author} · {formatUtc(ruling.createdAt)} · fresh for {ruling.freshnessDays} days
          </p>
          <Reasons items={ruling.reviewReasons} tone="text-warning-text" />
        </div>
      ) : (
        <p className="text-[13px] text-text-secondary">No ruling yet. A ruling records whether the control works, with a note.</p>
      )}
      {!readOnly && (
      <WriteGate><form onSubmit={submit} className="mt-4 grid gap-3 rounded-[10px] border border-border-subtle p-4 md:grid-cols-[180px_1fr_120px]">
        <div>
          <label htmlFor="ruling-decision" className={labelClass}>Decision</label>
          <select
            id="ruling-decision"
            value={decision}
            onChange={(event) => setDecision(event.target.value as RulingDecision)}
            className={`${fieldClass} h-9`}
          >
            {(Object.keys(DECISION_LABELS) as RulingDecision[]).map((key) => (
              <option key={key} value={key}>{DECISION_LABELS[key]}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="ruling-note" className={labelClass}>Note</label>
          <input id="ruling-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className={`${fieldClass} h-9`} />
        </div>
        <div>
          <label htmlFor="ruling-freshness" className={labelClass}>Fresh for (days)</label>
          <input
            id="ruling-freshness"
            type="number"
            min={1}
            max={365}
            value={freshness}
            onChange={(e) => setFreshness(e.target.value)}
            className={`${fieldClass} h-9`}
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 md:col-span-3">
          <Button type="submit" variant="secondary" disabled={write.busy}>
            <Gavel aria-hidden="true" className="size-4" strokeWidth={1.8} />
            {write.busy ? "Recording…" : "Record ruling"}
          </Button>
          <span className="text-[12px] text-text-muted">It goes stale when the evidence changes or the window ends.</span>
        </div>
        {write.error && <p role="alert" className="text-[13px] text-danger-text md:col-span-3">{write.error}</p>}
      </form></WriteGate>
      )}
    </section>
  );
}

function ExceptionPanel({ docket, onDone, readOnly }: { docket: ControlDocket; onDone: (r: DocketWrite) => void; readOnly: boolean }) {
  const [justification, setJustification] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [expiresOn, setExpiresOn] = useState("");
  const write = useWrite(onDone);
  const active = docket.exceptions.filter((e) => e.state === "active");
  const expired = docket.exceptions.filter((e) => e.state === "expired");

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = exceptionProblem({ justification, ownerName, expiresOn }, now());
    const expiresAt = expiryFromDate(expiresOn);
    if (problem || !expiresAt) return write.setError(problem ?? "Choose an expiry date.");
    const ok = await write.run(() =>
      addException(docket.framework, docket.ref, { tenantId: docket.tenantId, justification, ownerName, expiresAt }),
    );
    if (ok) {
      setJustification("");
      setExpiresOn("");
    }
  }

  return (
    <section aria-labelledby="exception-title">
      <SectionTitle aside="Accepted risk, up to 365 days">
        <span id="exception-title">Exceptions</span>
      </SectionTitle>
      {active.length === 0 && expired.length === 0 && (
        <p className="text-[13px] text-text-secondary">No exceptions for this control.</p>
      )}
      <ul className="space-y-2">
        {[...active, ...expired].map((exc) => (
          <li key={exc.id} className="rounded-[10px] border border-border-subtle bg-surface p-4 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-text-primary">
                {exc.state === "active" ? `Active until ${utcDay(exc.expiresAt)}` : `Expired ${utcDay(exc.expiresAt)}`}
              </span>
              <span className="text-text-muted">· owner {exc.ownerName}</span>
            </div>
            <p className="mt-1.5 text-text-secondary">{exc.justification}</p>
          </li>
        ))}
      </ul>
      {!readOnly && (
      <WriteGate><form onSubmit={submit} className="mt-4 grid gap-3 rounded-[10px] border border-border-subtle p-4 md:grid-cols-[1fr_200px_170px]">
        <div>
          <label htmlFor="exception-justification" className={labelClass}>Justification</label>
          <input
            id="exception-justification"
            value={justification}
            maxLength={2000}
            onChange={(e) => setJustification(e.target.value)}
            className={`${fieldClass} h-9`}
          />
        </div>
        <div>
          <label htmlFor="exception-owner" className={labelClass}>Owner</label>
          <input id="exception-owner" value={ownerName} maxLength={200} onChange={(e) => setOwnerName(e.target.value)} className={`${fieldClass} h-9`} />
        </div>
        <div>
          <label htmlFor="exception-expires" className={labelClass}>Expires on (UTC)</label>
          <input id="exception-expires" type="date" value={expiresOn} onChange={(e) => setExpiresOn(e.target.value)} className={`${fieldClass} h-9`} />
        </div>
        <div className="flex flex-wrap items-center gap-3 md:col-span-3">
          <Button type="submit" variant="secondary" disabled={write.busy}>
            <ShieldOff aria-hidden="true" className="size-4" strokeWidth={1.8} />
            {write.busy ? "Adding…" : "Add exception"}
          </Button>
          <span className="text-[12px] text-text-muted">While active, the control shows as Excepted. It drops off on its own when it expires.</span>
        </div>
        {write.error && <p role="alert" className="text-[13px] text-danger-text md:col-span-3">{write.error}</p>}
      </form></WriteGate>
      )}
    </section>
  );
}

function EvidencePanel({ docket, onDone, readOnly }: { docket: ControlDocket; onDone: (r: DocketWrite) => void; readOnly: boolean }) {
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const write = useWrite(onDone);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const problem = evidenceProblem(title, file);
    if (problem || !file) return write.setError(problem ?? "Choose a PDF or PNG file.");
    const ok = await write.run(() => uploadEvidence(docket.framework, docket.ref, docket.tenantId, title, file));
    if (ok) {
      setTitle("");
      setFile(null);
      setInputKey((k) => k + 1);
    }
  }

  return (
    <section aria-labelledby="evidence-title">
      <SectionTitle aside="PDF or PNG, up to 20 MB">
        <span id="evidence-title">Manual evidence</span>
      </SectionTitle>
      {docket.manualEvidence.length === 0 ? (
        <p className="text-[13px] text-text-secondary">No files attached.</p>
      ) : (
        <ul className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]">
          {docket.manualEvidence.map((item) => (
            <li key={item.id} className="flex flex-wrap items-baseline justify-between gap-2 px-4 py-2.5">
              <span className="text-text-primary">{item.title}</span>
              <span className="text-[12px] text-text-muted">
                {EVIDENCE_KIND_LABELS[item.kind] ?? item.kind} · {formatBytes(item.size)} ·{" "}
                <span className="font-technical">{shortHash(item.sha256)}</span> · {utcDay(item.collectedAt)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {!readOnly && (
      <WriteGate><form onSubmit={submit} className="mt-4 grid gap-3 rounded-[10px] border border-border-subtle p-4 md:grid-cols-[1fr_1fr]">
        <div>
          <label htmlFor="evidence-title-input" className={labelClass}>Title</label>
          <input id="evidence-title-input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} className={`${fieldClass} h-9`} />
        </div>
        <div>
          <label htmlFor="evidence-file" className={labelClass}>File</label>
          <input
            key={inputKey}
            id="evidence-file"
            type="file"
            accept="application/pdf,image/png,.pdf,.png"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className={`${fieldClass} py-1.5`}
          />
        </div>
        <div className="flex flex-wrap items-center gap-3 md:col-span-2">
          <Button type="submit" variant="secondary" disabled={write.busy}>
            <FileUp aria-hidden="true" className="size-4" strokeWidth={1.8} />
            {write.busy ? "Attaching…" : "Attach file"}
          </Button>
          <span className="text-[12px] text-text-muted">Stored by its hash and recorded in the ledger. Files are not displayed here.</span>
        </div>
        {write.error && <p role="alert" className="text-[13px] text-danger-text md:col-span-2">{write.error}</p>}
      </form></WriteGate>
      )}
    </section>
  );
}

function DocketDetail({
  docket,
  notice,
  onDone,
  readOnly,
  endDay,
}: {
  docket: ControlDocket;
  notice: string | null;
  onDone: (r: DocketWrite) => void;
  readOnly: boolean;
  endDay: string;
}) {
  return (
    <article aria-labelledby="docket-title" className="min-w-0 space-y-8">
      <header>
        <p className="font-technical text-[13px] text-text-muted">
          {docket.frameworkName} · {docket.ref}
        </p>
        <h2 id="docket-title" className="mt-1 text-[18px] font-semibold leading-6 text-text-primary">
          {docket.title}
        </h2>
        <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="docket-status">
          <StatusChip status={docket.status.status} />
          {docket.status.stale && <StatusChip status="stale" />}
        </div>
        <Reasons items={docket.status.reasons} />
        <Reasons items={docket.status.staleReasons} tone="text-warning-text" />
        {docket.ruling?.reviewStatus === "stale" && (
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[13px]">
            <span className="text-text-secondary">
              Ruling (attestation): {DECISION_LABELS[docket.ruling.decision]}, recorded {utcDay(docket.ruling.createdAt)}
            </span>
            <ReviewChip status="stale" />
            <a href="#ruling-title" className="text-text-primary underline decoration-text-muted underline-offset-2">
              Why
            </a>
          </div>
        )}
        {notice && (
          <p role="status" className="mt-3 text-[13px] text-success-text">
            {notice}{" "}
            <Link href="/ledger" className="underline underline-offset-2">
              View the ledger
            </Link>
          </p>
        )}
      </header>
      <TimelinePanel key={`${docket.framework}-${docket.ref}-${endDay}`} docket={docket} endDay={endDay} />
      <section>
        <SectionTitle>Control text</SectionTitle>
        {docket.text ? (
          <p className="whitespace-pre-line text-[13px] leading-5 text-text-secondary">{docket.text}</p>
        ) : (
          <p className="text-[13px] text-text-muted">
            {docket.textIncluded
              ? "No text in the catalog for this control."
              : "This framework's text is licensed and not included. Attach your own copy with adj catalog import-text."}
          </p>
        )}
        {docket.textSource === "owner" && <p className="mt-1 text-[12px] text-text-muted">Your own licensed text, local only.</p>}
      </section>
      <section>
        <SectionTitle aside={`Stale after ${docket.freshnessDays} days`}>Mapped checks</SectionTitle>
        <ChecksTable docket={docket} />
      </section>
      <WitnessesPanel docket={docket} />
      <RulingPanel docket={docket} onDone={onDone} readOnly={readOnly} />
      <ExceptionPanel docket={docket} onDone={onDone} readOnly={readOnly} />
      <EvidencePanel docket={docket} onDone={onDone} readOnly={readOnly} />
    </article>
  );
}

function Navigator({
  summary,
  filter,
  query,
  selected,
  onFilter,
  onQuery,
  onSelect,
}: {
  summary: DocketSummary;
  filter: StatusFilter;
  query: string;
  selected: string | null;
  onFilter: (f: StatusFilter) => void;
  onQuery: (q: string) => void;
  onSelect: (ref: string) => void;
}) {
  const rows = filterControls(summary.controls, filter, query);
  return (
    <nav aria-label="Controls" className="min-w-0">
      <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
        {FILTER_ORDER.map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={f === filter}
            onClick={() => onFilter(f)}
            className={[
              "h-7 rounded-full border px-2.5 text-[12px] font-medium transition-colors",
              f === filter ? "border-gold bg-gold-surface text-text-primary" : "border-border-subtle text-text-secondary hover:bg-surface-hover",
            ].join(" ")}
          >
            {filterLabel(f)} <span className="text-text-muted">{filterCount(summary.counts, f)}</span>
          </button>
        ))}
      </div>
      <label htmlFor="control-search" className="sr-only">Search controls</label>
      <input
        id="control-search"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        placeholder="Search ref or title"
        className={`${fieldClass} mt-3 h-9`}
      />
      <ul className="mt-3 max-h-[70vh] divide-y divide-border-subtle overflow-y-auto rounded-[10px] border border-border-subtle">
        {rows.length === 0 && <li className="px-4 py-3 text-[13px] text-text-muted">No controls match.</li>}
        {rows.map((row) => (
          <li key={row.ref}>
            <button
              type="button"
              onClick={() => onSelect(row.ref)}
              aria-current={row.ref === selected ? "true" : undefined}
              className={[
                "block w-full px-4 py-2.5 text-left transition-colors hover:bg-surface-hover",
                row.ref === selected ? "bg-surface-active" : "",
              ].join(" ")}
            >
              <span className="flex items-center justify-between gap-2">
                <span className="font-technical text-[13px] text-text-primary">{row.ref}</span>
                <span className="flex gap-1">
                  <StatusChip status={row.status.status} />
                  {row.status.stale && <StatusChip status="stale" />}
                </span>
              </span>
              <span className="mt-0.5 block truncate text-[12px] text-text-secondary">{row.title}</span>
              <span className="block text-[11px] text-text-muted">
                {checkCoverage(row.mappedChecks, row.checksWithResults)}
                {row.ruling ? ` · ruling ${row.ruling.reviewStatus}` : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function DocketsScreen() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const frameworkKey = params.get("framework") ?? "nist-csf-2";
  const selected = params.get("control");
  const at = asOf(params.get("at"), now());
  const filter = (FILTER_ORDER as string[]).includes(params.get("status") ?? "")
    ? (params.get("status") as StatusFilter)
    : "all";

  const [frameworks, setFrameworks] = useState<FrameworkSummary[]>([]);
  const [summary, setSummary] = useState<Load<DocketSummary>>({ state: "loading" });
  const [detail, setDetail] = useState<Load<ControlDocket> | null>(null);
  const [query, setQuery] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const setParam = useCallback(
    (updates: Record<string, string | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [key, value] of Object.entries(updates)) {
        if (value === null) next.delete(key);
        else next.set(key, value);
      }
      router.replace(`${pathname}?${next.toString()}`, { scroll: false });
    },
    [params, pathname, router],
  );

  useEffect(() => {
    listFrameworks()
      .then(setFrameworks)
      .catch(() => setFrameworks([]));
  }, []);

  const loadSummary = useCallback(() => {
    getDocketSummary(frameworkKey, at)
      .then((data) => setSummary({ state: "ready", data }))
      .catch((error: Error) => setSummary({ state: "error", message: error.message }));
  }, [frameworkKey, at]);

  useEffect(loadSummary, [loadSummary]);

  useEffect(() => {
    if (!selected) return;
    getControlDocket(frameworkKey, selected, at)
      .then((data) => setDetail({ state: "ready", data }))
      .catch((error: Error) => setDetail({ state: "error", message: error.message }));
  }, [frameworkKey, selected, at]);

  const onDone = useCallback(
    (result: DocketWrite) => {
      setDetail({ state: "ready", data: result.docket });
      setNotice(result.message);
      loadSummary();
    },
    [loadSummary],
  );

  const chosen = useMemo(() => frameworks.find((f) => f.key === frameworkKey), [frameworks, frameworkKey]);

  return (
    <PageBody>
      <PageHeader
        eyebrow="Evidence · Dockets"
        title="Dockets"
        description="A docket is a control and its evidence: mapped check results, run history, manual files, the ruling (attestation) and any exception."
      />
      <div className="mb-6 flex flex-wrap items-end gap-4">
        <div className="w-full max-w-[360px]">
          <label htmlFor="docket-framework" className={labelClass}>Framework</label>
          <select
            id="docket-framework"
            value={frameworkKey}
            onChange={(event) => {
              setSummary({ state: "loading" });
              setDetail(null);
              setNotice(null);
              setParam({ framework: event.target.value, control: null });
            }}
            className={`${fieldClass} h-9`}
          >
            {(frameworks.length ? frameworks : [{ key: frameworkKey, name: frameworkKey } as FrameworkSummary]).map((f) => (
              <option key={f.key} value={f.key}>{f.name}</option>
            ))}
          </select>
        </div>
        <div className="w-full max-w-[200px]">
          <label htmlFor="docket-at" className={labelClass}>View as of (UTC day)</label>
          <input
            id="docket-at"
            type="date"
            value={at ? at.slice(0, 10) : ""}
            max={now().toISOString().slice(0, 10)}
            onChange={(event) => {
              setSummary({ state: "loading" });
              if (selected) setDetail({ state: "loading" });
              setNotice(null);
              setParam({ at: event.target.value || null });
            }}
            className={`${fieldClass} h-9`}
          />
        </div>
        {summary.state === "ready" && (
          <p className="text-[12px] text-text-muted">
            {summary.data.tenantName} · statuses as of {formatUtc(summary.data.at)}
            {chosen && !chosen.textIncluded ? " · IDs and short titles only" : ""}
          </p>
        )}
      </div>
      {at && (
        <div role="note" className="mb-6 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[10px] border border-info-border bg-info-surface px-4 py-3 text-[13px] text-info-text">
          <span>
            Viewing statuses as of {formatUtc(at)}, from the evidence recorded by then. Rulings, exceptions and files can
            only be added in the present.
          </span>
          <button
            type="button"
            onClick={() => {
              setSummary({ state: "loading" });
              if (selected) setDetail({ state: "loading" });
              setParam({ at: null });
            }}
            className="font-semibold underline underline-offset-2"
          >
            Back to now
          </button>
        </div>
      )}
      {summary.state === "loading" && <LoadingRows label="Loading controls" />}
      {summary.state === "error" && (
        <ErrorState title="Can't load dockets" message={summary.message} action={<Button onClick={loadSummary}>Try again</Button>} />
      )}
      {summary.state === "ready" && (
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]">
          <Navigator
            summary={summary.data}
            filter={filter}
            query={query}
            selected={selected}
            onFilter={(f) => setParam({ status: f === "all" ? null : f })}
            onQuery={setQuery}
            onSelect={(ref) => {
              setDetail({ state: "loading" });
              setNotice(null);
              setParam({ control: ref });
            }}
          />
          <div className="min-w-0">
            {detail === null && (
              <EmptyState title="Choose a control">
                <p>Pick a control on the left to see its evidence. Start with Failing.</p>
              </EmptyState>
            )}
            {detail?.state === "loading" && <LoadingRows label="Loading the docket" />}
            {detail?.state === "error" && <ErrorState title="Can't load this control" message={detail.message} />}
            {detail?.state === "ready" && (
              <DocketDetail
                docket={detail.data}
                notice={notice}
                onDone={onDone}
                readOnly={Boolean(at)}
                endDay={(at ?? now().toISOString()).slice(0, 10)}
              />
            )}
          </div>
        </div>
      )}
    </PageBody>
  );
}

export default function DocketsPage() {
  return (
    <AppShell sectionLabel="Dockets">
      <Suspense fallback={<PageBody><LoadingRows label="Loading" /></PageBody>}>
        <DocketsScreen />
      </Suspense>
    </AppShell>
  );
}
