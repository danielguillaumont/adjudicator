"use client";

import { CheckCircle2, Info } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TableScroll } from "@/components/ui/table-scroll";
import { type ImportResponse, type RunSummary, type Tenant, listRuns, listTenants, uploadRun } from "@/lib/runs";
import { TOOLS, type Tool, formatUtc, outcomeSummary, shortHash, uploadProblem } from "@/lib/runs-format";
import { WriteGate } from "@/components/ui/write-gate";

type Submit =
  | { state: "idle" }
  | { state: "sending" }
  | { state: "done"; result: ImportResponse }
  | { state: "error"; message: string };

type Recent = { state: "loading" } | { state: "ready"; runs: RunSummary[] } | { state: "error"; message: string };

const fieldLabel = "text-[12px] font-medium text-text-secondary";
const inputClass =
  "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";

function ResultNotice({ result }: { result: ImportResponse }) {
  const Icon = result.created ? CheckCircle2 : Info;
  const tone = result.created
    ? "border-success-border bg-success-surface text-success-text"
    : "border-info-border bg-info-surface text-info-text";
  return (
    <section role="status" className={`rounded-[10px] border p-4 ${tone}`}>
      <div className="flex items-start gap-3">
        <Icon aria-hidden="true" className="mt-0.5 size-4 shrink-0" strokeWidth={1.8} />
        <div className="min-w-0 text-[13px] leading-[19px]">
          <p className="font-semibold">{result.created ? "Imported" : "Already imported"}</p>
          <p className="mt-1 text-text-secondary">{result.message}</p>
          {(result.runs?.length ?? 1) > 1 ? (
            <ul className="mt-1 text-text-muted">
              {result.runs?.map((run) => (
                <li key={run.id}>
                  {run.tenantName}: {outcomeSummary(run.outcomeCounts)}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-text-muted">{outcomeSummary(result.run.outcomeCounts)}</p>
          )}
          {result.tenantCreated && (result.runs?.length ?? 1) === 1 && (
            <p className="mt-1 text-text-muted">
              A new tenant was created from the file: {result.run.tenantName}.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function RecentRuns({ recent }: { recent: Recent }) {
  if (recent.state === "loading") return <LoadingRows label="Loading recent imports" />;
  if (recent.state === "error") return <ErrorState title="Cannot load recent imports" message={recent.message} />;
  if (recent.runs.length === 0) {
    return (
      <EmptyState title="No runs yet">
        <p>Imported ScubaGear, Maester and Prowler runs appear here, newest first.</p>
      </EmptyState>
    );
  }
  return (
    <TableScroll label="Recent imports">
      <table className="w-full min-w-[720px] text-left text-[13px]">
        <thead>
          <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
            <th scope="col" className="px-4 font-medium">Ran at</th>
            <th scope="col" className="px-4 font-medium">Tool</th>
            <th scope="col" className="px-4 font-medium">Tenant</th>
            <th scope="col" className="px-4 font-medium">Results</th>
            <th scope="col" className="px-4 font-medium">File SHA-256</th>
          </tr>
        </thead>
        <tbody>
          {recent.runs.map((run) => (
            <tr key={run.id} className="h-11 border-b border-border-subtle last:border-0 hover:bg-surface-hover">
              <td className="whitespace-nowrap px-4 font-technical text-text-secondary">{formatUtc(run.executedAt)}</td>
              <td className="whitespace-nowrap px-4 text-text-primary">
                {run.tool === "manual" ? "Manual" : TOOLS[run.tool].label}{" "}
                <span className="text-text-muted">{run.toolVersion}</span>
              </td>
              <td className="px-4 text-text-secondary">{run.tenantName}</td>
              <td className="px-4 text-text-secondary">{outcomeSummary(run.outcomeCounts)}</td>
              <td className="px-4 font-technical text-text-muted" title={run.artifactSha256}>
                {shortHash(run.artifactSha256)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

export default function ImportPage() {
  const [tool, setTool] = useState<Tool>("scubagear");
  const [file, setFile] = useState<File | null>(null);
  const [tenantId, setTenantId] = useState("");
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [submit, setSubmit] = useState<Submit>({ state: "idle" });
  const [recent, setRecent] = useState<Recent>({ state: "loading" });
  const fileInput = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => {
    listRuns()
      .then((runs) => setRecent({ state: "ready", runs }))
      .catch((error: Error) => setRecent({ state: "error", message: error.message }));
    listTenants()
      .then(setTenants)
      .catch(() => setTenants([]));
  }, []);

  useEffect(refresh, [refresh]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const reason = uploadProblem(file);
    setProblem(reason);
    if (reason !== null || file === null) {
      fileInput.current?.focus();
      return;
    }
    setSubmit({ state: "sending" });
    try {
      const result = await uploadRun(tool, file, tenantId || null);
      setSubmit({ state: "done", result });
      refresh();
    } catch (error) {
      setSubmit({ state: "error", message: (error as Error).message });
    }
  }

  return (
    <AppShell sectionLabel="Import results">
      <PageBody>
        <PageHeader
          eyebrow="Evidence"
          title="Import results"
          description="Upload ScubaGear, Maester or Prowler output. The file is kept unchanged and hashed; check details are redacted before they're stored."
        />
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
          <WriteGate><form onSubmit={onSubmit} noValidate className="space-y-5" aria-describedby="import-help">
            <fieldset className="min-w-0">
              <legend className={fieldLabel}>Tool</legend>
              <div className="mt-1.5 grid grid-cols-2 gap-2">
                {(Object.keys(TOOLS) as Tool[]).map((key) => (
                  <label
                    key={key}
                    className={`flex h-9 cursor-pointer items-center gap-2 rounded-[7px] border px-3 text-[13px] ${
                      tool === key
                        ? "border-gold-muted bg-gold-surface text-text-primary"
                        : "border-border bg-surface text-text-secondary hover:bg-surface-hover"
                    }`}
                  >
                    <input
                      type="radio"
                      name="tool"
                      value={key}
                      checked={tool === key}
                      onChange={() => setTool(key)}
                      className="accent-[var(--gold)]"
                    />
                    {TOOLS[key].label}
                  </label>
                ))}
              </div>
              <p id="import-help" className="mt-1.5 text-[12px] text-text-muted">
                Choose {TOOLS[tool].file}.
              </p>
            </fieldset>

            <div>
              <label htmlFor="results-file" className={fieldLabel}>
                Results file
              </label>
              <input
                ref={fileInput}
                id="results-file"
                type="file"
                accept=".json,application/json"
                aria-invalid={problem !== null}
                aria-describedby={problem ? "file-problem" : undefined}
                onChange={(event) => {
                  setFile(event.target.files?.[0] ?? null);
                  setProblem(null);
                }}
                className={`${inputClass} py-1.5 file:mr-3 file:rounded-[5px] file:border-0 file:bg-surface-active file:px-2.5 file:py-0.5 file:text-[12px] file:text-text-primary`}
              />
              {problem && (
                <p id="file-problem" className="mt-1.5 text-[12px] text-danger-text">
                  {problem}
                </p>
              )}
            </div>

            <div>
              <label htmlFor="tenant" className={fieldLabel}>
                Tenant
              </label>
              <select
                id="tenant"
                value={tenantId}
                onChange={(event) => setTenantId(event.target.value)}
                className={inputClass}
              >
                <option value="">Detect from the file</option>
                {tenants.map((tenant) => (
                  <option key={tenant.id} value={tenant.id}>
                    {tenant.displayName}
                  </option>
                ))}
              </select>
            </div>

            <Button type="submit" variant="primary" disabled={submit.state === "sending"}>
              {submit.state === "sending" ? "Importing…" : "Import"}
            </Button>

            {submit.state === "done" && <ResultNotice result={submit.result} />}
            {submit.state === "error" && (
              <ErrorState title="Nothing was imported" message={submit.message} />
            )}
          </form></WriteGate>

          <section aria-labelledby="recent-imports">
            <SectionTitle aside="Newest first">
              <span id="recent-imports">Recent runs</span>
            </SectionTitle>
            <RecentRuns recent={recent} />
          </section>
        </div>
      </PageBody>
    </AppShell>
  );
}
