"use client";

import { AlertTriangle, CheckCircle2, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TableScroll } from "@/components/ui/table-scroll";
import { plainLabel } from "@/lib/branding";
import { CheckpointsPanel } from "@/components/ledger/checkpoints-panel";
import { type LedgerRow, type LedgerVerifyResult, getLedger, verifyLedger } from "@/lib/ledger";
import { linkedArtifact, linkedHref, linkedSummary } from "@/lib/ledger-format";
import { formatUtc, shortHash } from "@/lib/runs-format";

type Rows =
  | { state: "loading" }
  | { state: "ready"; rows: LedgerRow[]; next: number | null; types: Record<string, string> }
  | { state: "error"; message: string };

type Verify = { state: "running" } | { state: "done"; result: LedgerVerifyResult } | { state: "error"; message: string };

const selectClass =
  "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";

function VerifyBanner({ verify, onRetry }: { verify: Verify; onRetry: () => void }) {
  if (verify.state === "running") {
    return (
      <p role="status" data-loading="true" className="mb-6 text-[13px] text-text-muted">
        Verifying the chain, signatures and artifact files…
      </p>
    );
  }
  if (verify.state === "error") {
    return (
      <div className="mb-6">
        <ErrorState
          title="Couldn't verify the ledger"
          message={verify.message}
          action={<Button onClick={onRetry}>Try again</Button>}
        />
      </div>
    );
  }
  const { result } = verify;
  if (!result.ok) {
    return (
      <section role="alert" className="mb-6 rounded-[10px] border border-danger-border bg-danger-surface p-4">
        <div className="flex items-start gap-3">
          <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-danger-text" strokeWidth={1.8} />
          <div className="text-[13px] leading-[19px]">
            <p className="font-semibold text-danger-text">The ledger failed verification</p>
            <p className="mt-1 text-text-secondary">{result.message}</p>
            <p className="mt-1 text-text-muted">
              {result.checked} entries before the break verified. Run <code className="font-technical">adj ledger verify</code>{" "}
              for the same report from the command line.
            </p>
          </div>
        </div>
      </section>
    );
  }
  return (
    <section role="status" className="mb-6 rounded-[10px] border border-success-border bg-success-surface p-4">
      <div className="flex items-start gap-3">
        <ShieldCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-success-text" strokeWidth={1.8} />
        <div className="text-[13px] leading-[19px]">
          <p className="font-semibold text-success-text">
            {result.checked === 0 ? "The ledger is empty" : `Chain verified: ${result.checked} entries`}
          </p>
          {result.checked > 0 && (
            <p className="mt-1 text-text-secondary">
              Every hash link and signature checks out, and {result.artifactsChecked} stored files still match
              their hashes. Head: entry {result.headSeq},{" "}
              <span className="font-technical">{shortHash(result.headHash ?? "")}</span>
              {result.publicKeyId && (
                <>
                  {" "}· key <span className="font-technical">{result.publicKeyId}</span>
                </>
              )}
              .
            </p>
          )}
        </div>
      </div>
    </section>
  );
}

function LedgerTable({ rows }: { rows: LedgerRow[] }) {
  return (
    <TableScroll label="Ledger entries">
      <table className="w-full min-w-[860px] text-left text-[13px]">
        <thead>
          <tr className="h-9 border-b border-border-subtle text-[12px] text-text-muted">
            <th scope="col" className="w-14 px-4 font-medium">#</th>
            <th scope="col" className="px-4 font-medium">Recorded</th>
            <th scope="col" className="px-4 font-medium">Entry</th>
            <th scope="col" className="px-4 font-medium">About</th>
            <th scope="col" className="px-4 font-medium">Actor</th>
            <th scope="col" className="px-4 font-medium">Entry hash</th>
            <th scope="col" className="px-4 font-medium">Check</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const artifact = linkedArtifact(row.payload);
            const href = linkedHref(row.entryType, row.payload);
            return (
              <tr key={row.seq} className="h-11 border-b border-border-subtle last:border-0 hover:bg-surface-hover">
                <td className="px-4 font-technical text-text-muted">{row.seq}</td>
                <td className="whitespace-nowrap px-4 font-technical text-text-secondary">{formatUtc(row.createdAt)}</td>
                <td className="whitespace-nowrap px-4 text-text-primary">{row.entryLabel}</td>
                <td className="px-4 text-text-secondary">
                  {href ? (
                    <Link href={href} className="text-text-primary underline decoration-text-muted underline-offset-2 hover:decoration-text-primary">
                      {linkedSummary(row.entryType, row.payload) || "Open"}
                    </Link>
                  ) : (
                    linkedSummary(row.entryType, row.payload) || "—"
                  )}
                  {row.tenantName && row.entryType !== "tenant.created" && (
                    <span className="text-text-muted"> · {row.tenantName}</span>
                  )}
                  {artifact && (
                    <span className="block font-technical text-[12px] text-text-muted" title={artifact}>
                      file {shortHash(artifact)}
                    </span>
                  )}
                </td>
                <td className="px-4 text-text-secondary">{row.actor}</td>
                <td className="px-4 font-technical text-text-muted" title={row.entryHash}>
                  {shortHash(row.entryHash)}
                </td>
                <td className="whitespace-nowrap px-4">
                  {row.verified ? (
                    <span className="inline-flex items-center gap-1.5 text-success-text">
                      <CheckCircle2 aria-hidden="true" className="size-3.5" strokeWidth={1.8} />
                      Verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-danger-text" title={row.problem ?? undefined}>
                      <AlertTriangle aria-hidden="true" className="size-3.5" strokeWidth={1.8} />
                      {row.problem ?? "Problem"}
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </TableScroll>
  );
}

export default function LedgerPage() {
  const [entryType, setEntryType] = useState("");
  const [rows, setRows] = useState<Rows>({ state: "loading" });
  const [verify, setVerify] = useState<Verify>({ state: "running" });
  const [loadingMore, setLoadingMore] = useState(false);

  const loadVerify = useCallback(() => {
    verifyLedger()
      .then((result) => setVerify({ state: "done", result }))
      .catch((error: Error) => setVerify({ state: "error", message: error.message }));
  }, []);

  useEffect(loadVerify, [loadVerify]);

  function retryVerify() {
    setVerify({ state: "running" });
    loadVerify();
  }

  function chooseType(value: string) {
    setRows({ state: "loading" });
    setEntryType(value);
  }

  useEffect(() => {
    getLedger({ entryType })
      .then((page) => setRows({ state: "ready", rows: page.entries, next: page.nextBeforeSeq, types: page.entryTypes }))
      .catch((error: Error) => setRows({ state: "error", message: error.message }));
  }, [entryType]);

  async function loadMore() {
    if (rows.state !== "ready" || rows.next === null) return;
    setLoadingMore(true);
    try {
      const page = await getLedger({ entryType, beforeSeq: rows.next });
      setRows({ ...rows, rows: [...rows.rows, ...page.entries], next: page.nextBeforeSeq });
    } catch (error) {
      setRows({ state: "error", message: (error as Error).message });
    } finally {
      setLoadingMore(false);
    }
  }

  return (
    <AppShell sectionLabel="Ledger">
      <PageBody>
        <PageHeader
          eyebrow={`Ledger · ${plainLabel("Ledger")}`}
          title="Ledger"
          description="Every import is recorded here in order. Each entry is hash-linked to the one before and signed with this installation's key, so any change is detectable."
        />
        <VerifyBanner verify={verify} onRetry={retryVerify} />
        <CheckpointsPanel
          onCreated={() => {
            retryVerify();
            chooseType(entryType);
          }}
        />
        <div className="mb-4 max-w-[260px]">
          <label htmlFor="entry-type" className="text-[12px] font-medium text-text-secondary">
            Entry type
          </label>
          <select
            id="entry-type"
            value={entryType}
            onChange={(event) => chooseType(event.target.value)}
            className={selectClass}
          >
            <option value="">All entries</option>
            {rows.state === "ready" &&
              Object.entries(rows.types).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
          </select>
        </div>
        {rows.state === "loading" && <LoadingRows label="Loading ledger entries" />}
        {rows.state === "error" && <ErrorState title="Cannot load the ledger" message={rows.message} />}
        {rows.state === "ready" && rows.rows.length === 0 && (
          <EmptyState
            title={entryType ? "No entries of this type" : "No entries yet"}
            action={
              entryType ? undefined : (
                <LinkButton href="/import" variant="primary">
                  Import results
                </LinkButton>
              )
            }
          >
            <p>Entries appear here when you import results. Nothing is ever edited or removed.</p>
          </EmptyState>
        )}
        {rows.state === "ready" && rows.rows.length > 0 && (
          <>
            <LedgerTable rows={rows.rows} />
            {rows.next !== null && (
              <div className="mt-4">
                <Button onClick={loadMore} disabled={loadingMore}>
                  {loadingMore ? "Loading…" : "Show older entries"}
                </Button>
              </div>
            )}
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
