"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { CHANGE_LABELS, CHANGE_ORDER, changeCountLine } from "@/lib/overview-format";
import { type RunDetail, type RunDiff, type RunSummary, diffRun, getRun, listRunsBy } from "@/lib/runs";
import { OUTCOME_LABELS, OUTCOME_ORDER, type Outcome, TOOLS, type Tool, formatUtc, outcomeSummary, shortHash } from "@/lib/runs-format";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };

const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";

function toolLabel(run: RunSummary): string {
  return run.tool === "manual" ? "Manual" : TOOLS[run.tool].label;
}

function DiffView({ diff }: { diff: RunDiff }) {
  return (
    <section aria-labelledby="diff-title">
      <SectionTitle aside={changeCountLine(diff.counts, diff.unchanged)}>
        <span id="diff-title">
          Changes since {formatUtc(diff.before.executedAt)}
        </span>
      </SectionTitle>
      {diff.changes.length === 0 ? (
        <p className="text-[13px] text-text-secondary">Every check had the same result in both runs.</p>
      ) : (
        <div className="space-y-5">
          {CHANGE_ORDER.filter((kind) => diff.changes.some((c) => c.kind === kind)).map((kind) => (
            <div key={kind}>
              <h3 className="mb-2 text-[13px] font-semibold text-text-primary">{CHANGE_LABELS[kind]}</h3>
              <ul className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]">
                {diff.changes
                  .filter((c) => c.kind === kind)
                  .map((c) => (
                    <li key={c.checkRef} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
                      <span className="min-w-0">
                        <span className="font-technical text-text-primary">{c.checkRef}</span>
                        <span className="block text-text-secondary">{c.title}</span>
                      </span>
                      <span className={kind === "new_fail" ? "text-danger-text" : kind === "new_pass" ? "text-success-text" : "text-text-secondary"}>
                        {c.before ? OUTCOME_LABELS[c.before] : "Not in run"} → {c.after ? OUTCOME_LABELS[c.after] : "Not in run"}
                      </span>
                    </li>
                  ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Results({ run }: { run: RunDetail }) {
  const [outcome, setOutcome] = useState<Outcome | "all">("all");
  const present = OUTCOME_ORDER.filter((o) => (run.outcomeCounts[o] ?? 0) > 0);
  const rows = run.results
    .filter((r) => outcome === "all" || r.outcome === outcome)
    .sort((a, b) => OUTCOME_ORDER.indexOf(a.outcome) - OUTCOME_ORDER.indexOf(b.outcome) || a.checkRef.localeCompare(b.checkRef));
  return (
    <section aria-labelledby="results-title">
      <SectionTitle aside="Details are redacted before storage.">
        <span id="results-title">Results</span>
      </SectionTitle>
      <div role="group" aria-label="Filter by outcome" className="mb-3 flex flex-wrap gap-1.5">
        {(["all", ...present] as const).map((o) => (
          <button
            key={o}
            type="button"
            aria-pressed={o === outcome}
            onClick={() => setOutcome(o)}
            className={[
              "h-7 rounded-full border px-2.5 text-[12px] font-medium",
              o === outcome ? "border-gold bg-gold-surface text-text-primary" : "border-border-subtle text-text-secondary hover:bg-surface-hover",
            ].join(" ")}
          >
            {o === "all" ? "All" : OUTCOME_LABELS[o]}{" "}
            <span className="text-text-muted">{o === "all" ? run.resultCount : run.outcomeCounts[o]}</span>
          </button>
        ))}
      </div>
      <ul className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]">
        {rows.map((r) => (
          <li key={r.id} className="px-4 py-2.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="font-technical text-text-primary">{r.checkRef}</span>
              <span className="font-medium text-text-primary">{OUTCOME_LABELS[r.outcome]}</span>
            </div>
            <p className="text-text-secondary">{r.title}</p>
            {r.override && (
              <p className="text-[12px] text-text-muted">
                Owner override ({r.override}); the tool said {r.originalOutcome ? OUTCOME_LABELS[r.originalOutcome] : "unknown"}.
              </p>
            )}
            {r.detailsRedacted && (
              <details className="mt-1">
                <summary className="cursor-pointer text-[12px] text-text-muted">Details (redacted)</summary>
                <p className="mt-1 whitespace-pre-line break-words text-[12px] text-text-secondary">{r.detailsRedacted}</p>
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function RunsScreen() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const runId = params.get("run");
  const against = params.get("against") ?? undefined;
  const toolParam = params.get("tool");
  const tool: Tool | undefined = toolParam === "maester" || toolParam === "scubagear" || toolParam === "prowler" || toolParam === "tcm" || toolParam === "checks" ? toolParam : undefined;

  const [runs, setRuns] = useState<Load<RunSummary[]>>({ state: "loading" });
  const manyTenants = runs.state === "ready" && new Set(runs.data.map((r) => r.tenantId)).size > 1;
  const [detail, setDetail] = useState<Load<RunDetail> | null>(null);
  const [diff, setDiff] = useState<Load<RunDiff> | null>(null);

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

  const loadRuns = useCallback(() => {
    listRunsBy({ tool, limit: 500 })
      .then((data) => setRuns({ state: "ready", data }))
      .catch((error: Error) => setRuns({ state: "error", message: error.message }));
  }, [tool]);

  useEffect(loadRuns, [loadRuns]);

  useEffect(() => {
    if (!runId) return;
    getRun(runId)
      .then((data) => setDetail({ state: "ready", data }))
      .catch((error: Error) => setDetail({ state: "error", message: error.message }));
    diffRun(runId, against)
      .then((data) => setDiff({ state: "ready", data }))
      .catch((error: Error) => setDiff({ state: "error", message: error.message }));
  }, [runId, against]);

  const sameTool = useMemo(() => {
    if (runs.state !== "ready" || detail?.state !== "ready") return [];
    return runs.data.filter((r) => r.tool === detail.data.tool && r.tenantId === detail.data.tenantId && r.id !== detail.data.id);
  }, [runs, detail]);

  function open(id: string) {
    setDetail({ state: "loading" });
    setDiff({ state: "loading" });
    setParam({ run: id, against: null });
  }

  return (
    <PageBody>
      <PageHeader
        eyebrow="Evidence · Runs"
        title="Runs"
        description="Every imported ScubaGear, Maester and Prowler run, and what changed between any two runs of the same tool."
        actions={<LinkButton href="/import">Import results</LinkButton>}
      />
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(280px,360px)_minmax(0,1fr)]">
        <nav aria-label="Runs" className="min-w-0">
          <label htmlFor="runs-tool" className={labelClass}>Tool</label>
          <select
            id="runs-tool"
            value={tool ?? ""}
            onChange={(event) => {
              setRuns({ state: "loading" });
              setParam({ tool: event.target.value || null });
            }}
            className={fieldClass}
          >
            <option value="">All tools</option>
            <option value="maester">Maester</option>
            <option value="scubagear">ScubaGear</option>
            <option value="prowler">Prowler</option>
            <option value="tcm">Microsoft TCM</option>
            <option value="checks">Custom checks</option>
          </select>
          {runs.state === "loading" && <LoadingRows label="Loading runs" />}
          {runs.state === "error" && (
            <ErrorState title="Can't load runs" message={runs.message} action={<Button onClick={loadRuns}>Try again</Button>} />
          )}
          {runs.state === "ready" && runs.data.length === 0 && (
            <p className="mt-3 text-[13px] text-text-secondary">No runs yet. Import a ScubaGear, Maester or Prowler results file.</p>
          )}
          {runs.state === "ready" && runs.data.length > 0 && (
            <ul className="mt-3 max-h-[70vh] divide-y divide-border-subtle overflow-y-auto rounded-[10px] border border-border-subtle">
              {runs.data.map((run) => (
                <li key={run.id}>
                  <button
                    type="button"
                    onClick={() => open(run.id)}
                    aria-current={run.id === runId ? "true" : undefined}
                    className={["block w-full px-4 py-2.5 text-left hover:bg-surface-hover", run.id === runId ? "bg-surface-active" : ""].join(" ")}
                  >
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="font-technical text-[13px] text-text-primary">{formatUtc(run.executedAt)}</span>
                      <span className="text-[12px] text-text-muted">{toolLabel(run)}</span>
                    </span>
                    <span className="block truncate text-[12px] text-text-secondary">
                      {manyTenants ? `${run.tenantName} · ` : ""}
                      {outcomeSummary(run.outcomeCounts)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>
        <div className="min-w-0 space-y-8">
          {!runId && (
            <EmptyState title="Choose a run">
              <p>Pick a run to see its results and what changed since the run before it.</p>
            </EmptyState>
          )}
          {detail?.state === "loading" && <LoadingRows label="Loading the run" />}
          {detail?.state === "error" && <ErrorState title="Can't load this run" message={detail.message} />}
          {detail?.state === "ready" && (
            <>
              <header>
                <p className="text-[13px] text-text-muted">
                  {toolLabel(detail.data)} {detail.data.toolVersion} · {detail.data.tenantName}
                </p>
                <h2 className="mt-1 text-[18px] font-semibold text-text-primary">Run of {formatUtc(detail.data.executedAt)}</h2>
                <p className="mt-1 text-[13px] text-text-secondary">{outcomeSummary(detail.data.outcomeCounts)}</p>
                <p className="mt-1 text-[12px] text-text-muted">
                  Imported {formatUtc(detail.data.importedAt)} · file <span className="font-technical">{shortHash(detail.data.artifactSha256)}</span> ·{" "}
                  <Link href="/ledger" className="text-gold underline underline-offset-2">
                    in the ledger
                  </Link>
                </p>
              </header>
              {sameTool.length > 0 && (
                <div className="max-w-[360px]">
                  <label htmlFor="compare-with" className={labelClass}>Compare with</label>
                  <select
                    id="compare-with"
                    value={against ?? ""}
                    onChange={(event) => {
                      setDiff({ state: "loading" });
                      setParam({ against: event.target.value || null });
                    }}
                    className={fieldClass}
                  >
                    <option value="">The run before it</option>
                    {sameTool.map((r) => (
                      <option key={r.id} value={r.id}>{formatUtc(r.executedAt)}</option>
                    ))}
                  </select>
                </div>
              )}
              {diff?.state === "loading" && <LoadingRows label="Comparing runs" rows={2} />}
              {diff?.state === "error" && <p className="text-[13px] text-text-secondary">{diff.message}</p>}
              {diff?.state === "ready" && <DiffView diff={diff.data} />}
              <Results run={detail.data} />
            </>
          )}
        </div>
      </div>
    </PageBody>
  );
}

export default function RunsPage() {
  return (
    <AppShell sectionLabel="Runs">
      <Suspense fallback={<PageBody><LoadingRows label="Loading" /></PageBody>}>
        <RunsScreen />
      </Suspense>
    </AppShell>
  );
}
