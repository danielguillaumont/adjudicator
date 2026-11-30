"use client";

import { Check, Sparkles, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { WriteGate } from "@/components/ui/write-gate";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TableScroll } from "@/components/ui/table-scroll";
import {
  type AiStatus,
  type CheckRow,
  type FrameworkDetail,
  type MappingRow,
  decideMapping,
  getAiStatus,
  getFramework,
  listFrameworks,
  listMappings,
  searchChecks,
  suggestMappings,
} from "@/lib/frameworks";
import {
  type FrameworkSummary,
  ORIGIN_LABELS,
  STATUS_LABELS,
  coverageLine,
  suggestionBlocker,
  textNote,
} from "@/lib/frameworks-format";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };

const inputClass =
  "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";

function ApprovalCard({ row, onDecided }: { row: MappingRow; onDecided: (row: MappingRow) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function decide(decision: "approve" | "reject") {
    setBusy(decision);
    setError(null);
    try {
      onDecided(await decideMapping(row.id, decision, note));
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <article className="rounded-[10px] border border-border-subtle bg-surface p-5">
      <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-text-muted">
        {ORIGIN_LABELS[row.origin]} · {row.suggestedBy ?? "unknown source"}
      </p>
      <h3 className="mt-2 text-[14px] font-semibold text-text-primary">
        <span className="font-technical">{row.checkRef}</span> → {row.frameworkName}{" "}
        <span className="font-technical">{row.controlRef}</span>
      </h3>
      <dl className="mt-3 grid gap-2 text-[13px] leading-[19px] sm:grid-cols-[110px_1fr]">
        <dt className="text-text-muted">Check</dt>
        <dd className="text-text-secondary">{row.checkTitle}</dd>
        <dt className="text-text-muted">Control</dt>
        <dd className="text-text-secondary">{row.controlTitle}</dd>
        <dt className="text-text-muted">Reason</dt>
        <dd className="text-text-secondary">{row.rationale}</dd>
        {row.citationExcerpt && (
          <>
            <dt className="text-text-muted">Quoted text</dt>
            <dd className="text-text-secondary">
              <q>{row.citationExcerpt}</q>
              <span className="block text-[12px] text-text-muted">Checked: this appears word for word in the control.</span>
            </dd>
          </>
        )}
      </dl>
      <p className="mt-3 text-[12px] text-text-muted">
        Approving makes this check count as evidence for the control. The decision is recorded in the ledger.
      </p>
      <div className="mt-3 max-w-[520px]">
        <label htmlFor={`note-${row.id}`} className="text-[12px] font-medium text-text-secondary">
          Note (optional)
        </label>
        <input
          id={`note-${row.id}`}
          value={note}
          maxLength={500}
          onChange={(event) => setNote(event.target.value)}
          className={inputClass}
        />
      </div>
      {error && <p role="alert" className="mt-3 text-[13px] text-danger-text">{error}</p>}
      <div className="mt-4 flex flex-wrap gap-2.5">
        <Button variant="primary" disabled={busy !== null} onClick={() => decide("approve")}>
          <Check aria-hidden="true" className="size-4" strokeWidth={1.8} />
          {busy === "approve" ? "Approving…" : "Approve"}
        </Button>
        <Button variant="danger" disabled={busy !== null} onClick={() => decide("reject")}>
          <X aria-hidden="true" className="size-4" strokeWidth={1.8} />
          {busy === "reject" ? "Rejecting…" : "Reject"}
        </Button>
      </div>
    </article>
  );
}

function ReviewQueue({ pending, onDecided }: { pending: Load<MappingRow[]>; onDecided: (row: MappingRow) => void }) {
  if (pending.state === "loading") return <LoadingRows label="Loading suggestions" rows={2} />;
  if (pending.state === "error") return <ErrorState title="Can't load suggestions" message={pending.message} />;
  if (pending.data.length === 0) {
    return (
      <p className="rounded-[10px] border border-border-subtle bg-surface p-4 text-[13px] text-text-secondary">
        Nothing waiting for review. AI suggestions land here as pending until you approve or reject them.
      </p>
    );
  }
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      {pending.data.map((row) => (
        <ApprovalCard key={row.id} row={row} onDecided={onDecided} />
      ))}
    </div>
  );
}

function SuggestPanel({
  ai,
  frameworks,
  onCreated,
}: {
  ai: AiStatus | null;
  frameworks: FrameworkSummary[];
  onCreated: () => void;
}) {
  const grounded = frameworks.filter((f) => f.aiAvailable);
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<CheckRow[]>([]);
  const [checkRef, setCheckRef] = useState("");
  const [frameworkKey, setFrameworkKey] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  const chosenFramework = frameworks.find((f) => f.key === (frameworkKey || grounded[0]?.key)) ?? null;
  const blocker = suggestionBlocker({ aiEnabled: ai?.enabled ?? false, checkRef, framework: chosenFramework, consent });

  async function search(value: string) {
    setQuery(value);
    setCheckRef("");
    if (value.trim().length < 2) {
      setMatches([]);
      return;
    }
    try {
      setMatches(await searchChecks(value.trim()));
    } catch {
      setMatches([]);
    }
  }

  async function send() {
    if (blocker || !chosenFramework) return;
    setBusy(true);
    setResult(null);
    try {
      const response = await suggestMappings(checkRef, chosenFramework.key, consent);
      setResult({ ok: true, message: response.message });
      setConsent(false);
      onCreated();
    } catch (failure) {
      setResult({ ok: false, message: (failure as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-[10px] border border-border-subtle bg-surface p-5">
      <div className="flex items-start gap-3">
        <Sparkles aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-gold" strokeWidth={1.8} />
        <div className="min-w-0 flex-1 text-[13px] leading-[19px]">
          <h3 className="font-semibold text-text-primary">Ask for mapping suggestions</h3>
          <p className="mt-1 text-text-secondary">
            {ai?.enabled
              ? `Provider: ${ai.provider}${ai.model ? ` · model ${ai.model}` : ""}. Suggestions are checked against the control text and wait for your approval.`
              : "AI suggestions are off (the default). Set ADJ_AI_PROVIDER, ADJ_AI_MODEL and ADJ_AI_API_KEY to turn them on."}
          </p>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div>
              <label htmlFor="check-search" className="text-[12px] font-medium text-text-secondary">
                Check
              </label>
              <input
                id="check-search"
                value={checkRef || query}
                placeholder="Search, e.g. MT.1007 or MFA"
                onChange={(event) => search(event.target.value)}
                className={inputClass}
                autoComplete="off"
              />
              {!checkRef && matches.length > 0 && (
                <ul className="mt-1 max-h-56 overflow-y-auto rounded-[7px] border border-border bg-surface" aria-label="Matching checks">
                  {matches.map((match) => (
                    <li key={match.checkRef}>
                      <button
                        type="button"
                        onClick={() => {
                          setCheckRef(match.checkRef);
                          setMatches([]);
                        }}
                        className="block w-full px-3 py-2 text-left hover:bg-surface-hover"
                      >
                        <span className="font-technical text-text-primary">{match.checkRef}</span>
                        <span className="block truncate text-[12px] text-text-muted">{match.title}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <label htmlFor="suggest-framework" className="text-[12px] font-medium text-text-secondary">
                Framework (full text only)
              </label>
              <select
                id="suggest-framework"
                value={chosenFramework?.key ?? ""}
                onChange={(event) => setFrameworkKey(event.target.value)}
                className={inputClass}
              >
                {grounded.map((f) => (
                  <option key={f.key} value={f.key}>
                    {f.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <label className="mt-4 flex items-start gap-2.5 text-text-secondary">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
              className="mt-0.5 size-4 accent-[var(--color-gold)]"
            />
            <span>
              Send this one request. {ai?.sends ?? "The check's title and the framework's published control text."}
            </span>
          </label>
          {result && (
            <p role={result.ok ? "status" : "alert"} className={`mt-3 ${result.ok ? "text-success-text" : "text-danger-text"}`}>
              {result.message}
            </p>
          )}
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Button variant="primary" disabled={busy || blocker !== null} onClick={send}>
              {busy ? "Asking…" : "Suggest mappings"}
            </Button>
            {blocker && <span className="text-[12px] text-text-muted">{blocker}</span>}
          </div>
        </div>
      </div>
    </section>
  );
}

function FrameworkCards({
  frameworks,
  selected,
  onSelect,
}: {
  frameworks: FrameworkSummary[];
  selected: string | null;
  onSelect: (key: string) => void;
}) {
  return (
    <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
      {frameworks.map((f) => {
        const active = f.key === selected;
        return (
          <button
            key={f.key}
            type="button"
            aria-pressed={active}
            onClick={() => onSelect(f.key)}
            className={[
              "rounded-[10px] border bg-surface p-4 text-left transition-colors hover:bg-surface-hover",
              active ? "border-gold" : "border-border-subtle",
            ].join(" ")}
          >
            <span className="block text-[14px] font-semibold text-text-primary">{f.name}</span>
            <span className="mt-0.5 block text-[12px] text-text-muted">Version {f.version}</span>
            <span className="mt-2 block text-[13px] text-text-secondary">{coverageLine(f)}</span>
            {f.mappings.pending > 0 && (
              <span className="mt-1 block text-[12px] text-warning-text">{f.mappings.pending} waiting for review</span>
            )}
            <span className="mt-2 block text-[12px] text-text-muted">{textNote(f)}</span>
          </button>
        );
      })}
    </div>
  );
}

function ControlsTable({ detail }: { detail: FrameworkDetail }) {
  return (
    <TableScroll label="Framework controls">
      <table className="w-full min-w-[820px] text-left text-[13px]">
        <thead>
          <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
            <th scope="col" className="w-36 px-4 font-medium">Control</th>
            <th scope="col" className="px-4 font-medium">Title</th>
            <th scope="col" className="w-[40%] px-4 font-medium">Mapped checks</th>
          </tr>
        </thead>
        <tbody>
          {detail.controls.map((control) => (
            <tr key={control.ref} className="border-b border-border-subtle align-top last:border-0 hover:bg-surface-hover">
              <td className="px-4 py-2.5 font-technical text-text-primary">{control.ref}</td>
              <td className="px-4 py-2.5 text-text-secondary">
                {control.title}
                {control.family && <span className="block text-[12px] text-text-muted">{control.family}</span>}
                {control.textSource === "owner" && <span className="block text-[12px] text-text-muted">Your text attached</span>}
              </td>
              <td className="px-4 py-2.5">
                {control.mappings.length === 0 ? (
                  <span className="text-text-muted">None yet</span>
                ) : (
                  <ul className="flex flex-wrap gap-1.5">
                    {control.mappings.map((m) => (
                      <li
                        key={m.id}
                        title={`${m.checkTitle} · ${ORIGIN_LABELS[m.origin]} · ${STATUS_LABELS[m.status]}`}
                        className={[
                          "rounded-[6px] border px-2 py-0.5 font-technical text-[12px]",
                          m.status === "approved" ? "border-border text-text-secondary" : "",
                          m.status === "pending" ? "border-warning-border text-warning-text" : "",
                          m.status === "rejected" ? "border-border-subtle text-text-muted line-through" : "",
                        ].join(" ")}
                      >
                        {m.checkRef}
                        <span className="sr-only"> ({STATUS_LABELS[m.status]})</span>
                      </li>
                    ))}
                  </ul>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableScroll>
  );
}

export default function FrameworksPage() {
  const [frameworks, setFrameworks] = useState<Load<FrameworkSummary[]>>({ state: "loading" });
  const [pending, setPending] = useState<Load<MappingRow[]>>({ state: "loading" });
  const [ai, setAi] = useState<AiStatus | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Load<FrameworkDetail> | null>(null);

  const refresh = useCallback(() => {
    listFrameworks()
      .then((data) => {
        setFrameworks({ state: "ready", data });
        setSelected((current) => current ?? data.find((f) => f.key === "nist-csf-2")?.key ?? data[0]?.key ?? null);
      })
      .catch((error: Error) => setFrameworks({ state: "error", message: error.message }));
    listMappings({ status: "pending" })
      .then((data) => setPending({ state: "ready", data }))
      .catch((error: Error) => setPending({ state: "error", message: error.message }));
  }, []);

  useEffect(refresh, [refresh]);

  useEffect(() => {
    getAiStatus()
      .then(setAi)
      .catch(() => setAi(null));
  }, []);

  useEffect(() => {
    if (!selected) return;
    getFramework(selected)
      .then((data) => setDetail({ state: "ready", data }))
      .catch((error: Error) => setDetail({ state: "error", message: error.message }));
  }, [selected, pending]);

  function choose(key: string) {
    setDetail({ state: "loading" });
    setSelected(key);
  }

  function decided(row: MappingRow) {
    setPending((current) =>
      current.state === "ready" ? { state: "ready", data: current.data.filter((r) => r.id !== row.id) } : current,
    );
    listFrameworks()
      .then((data) => setFrameworks({ state: "ready", data }))
      .catch(() => undefined);
  }

  const chosen = frameworks.state === "ready" ? frameworks.data.find((f) => f.key === selected) : undefined;

  return (
    <AppShell sectionLabel="Frameworks">
      <PageBody>
        <PageHeader
          eyebrow="Setup · Frameworks and mappings"
          title="Frameworks"
          description="Which checks count as evidence for which controls. Curated mappings ship with Adjudicator; AI suggestions and your own mappings need your approval, and every decision is recorded in the ledger."
        />
        {frameworks.state === "loading" && <LoadingRows label="Loading frameworks" />}
        {frameworks.state === "error" && <ErrorState title="Can't load frameworks" message={frameworks.message} />}
        {frameworks.state === "ready" && frameworks.data.length === 0 && (
          <EmptyState title="No frameworks loaded">
            <p>
              Run <code className="font-technical">adj catalog sync</code> (or <code className="font-technical">adj db upgrade</code>) to load
              the catalogs that ship with Adjudicator.
            </p>
          </EmptyState>
        )}
        {frameworks.state === "ready" && frameworks.data.length > 0 && (
          <div className="space-y-10">
            <section>
              <SectionTitle aside={pending.state === "ready" ? `${pending.data.length} waiting` : undefined}>
                Review suggestions
              </SectionTitle>
              <WriteGate>
                <ReviewQueue pending={pending} onDecided={decided} />
              </WriteGate>
            </section>
            <WriteGate>
              <SuggestPanel ai={ai} frameworks={frameworks.data} onCreated={refresh} />
            </WriteGate>
            <section>
              <SectionTitle>Frameworks</SectionTitle>
              <FrameworkCards frameworks={frameworks.data} selected={selected} onSelect={choose} />
            </section>
            {chosen && (
              <section>
                <SectionTitle aside={chosen.licence}>{chosen.name} controls</SectionTitle>
                {(detail === null || detail.state === "loading") && <LoadingRows label="Loading controls" />}
                {detail?.state === "error" && <ErrorState title="Can't load controls" message={detail.message} />}
                {detail?.state === "ready" && <ControlsTable detail={detail.data} />}
                {detail?.state === "ready" && (
                  <p className="mt-3 text-[12px] text-text-muted">
                    Struck-through checks were rejected. Pending ones are waiting for review above.
                  </p>
                )}
              </section>
            )}
          </div>
        )}
      </PageBody>
    </AppShell>
  );
}
