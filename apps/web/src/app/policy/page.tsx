"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { type PolicyOverview, getPolicy } from "@/lib/policy";
import { driftSummary, shortSha } from "@/lib/policy-format";
import { formatUtc } from "@/lib/runs-format";

type Load = { state: "loading" } | { state: "ready"; data: PolicyOverview } | { state: "error"; message: string };
const card = "min-w-0 rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px] [overflow-wrap:anywhere]";

export default function PolicyPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const refresh = useCallback(() => {
    getPolicy()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Policy repository">
      <PageBody>
        <PageHeader
          eyebrow="Evidence as code · change control"
          title="Policy repository"
          description="Mappings, exceptions, freshness windows and your own rules, kept as reviewed files in Git. Each sync is ledgered with the commit it applied; changes made here since show as drift. Apply with adj policy sync."
        />
        {load.state === "loading" && <LoadingRows label="Loading the policy repository" />}
        {load.state === "error" && (
          <ErrorState title="Can't load the policy repository" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && !data.managed && (
          <EmptyState title="Not managed from a repository yet">
            <p>Start one with adj policy export --repo FOLDER, commit it, then run adj policy sync.</p>
          </EmptyState>
        )}
        {data && data.managed && (
          <>
            <h2 className="mb-2 text-[15px] font-semibold">Drift</h2>
            <p className="mb-2 text-[13px]">{driftSummary(data.drift)}</p>
            {data.drift.length > 0 && (
              <ul className="mb-8 space-y-2">
                {data.drift.map((line) => (
                  <li key={line} className={card}>
                    <span className={`mr-2 rounded-full border px-2 py-0.5 text-[12px] ${TONE_CLASSES.warning}`}>Not in the repository</span>
                    {line}
                  </li>
                ))}
              </ul>
            )}
            <h2 className="mb-2 mt-6 text-[15px] font-semibold">Syncs</h2>
            <ol className="space-y-3">
              {data.syncs.map((sync) => (
                <li key={sync.id} className={card}>
                  <p className="font-semibold">
                    Commit <code title={sync.commit}>{shortSha(sync.commit)}</code> by {sync.author}
                  </p>
                  <p className="text-[12px] text-text-muted">Applied {formatUtc(sync.syncedAt)}</p>
                  {sync.changes.length === 0 ? (
                    <p className="mt-1 text-text-secondary">No changes: Adjudicator already matched.</p>
                  ) : (
                    <ul className="mt-1 list-disc pl-5 text-text-secondary">
                      {sync.changes.map((line) => (
                        <li key={line}>{line}</li>
                      ))}
                    </ul>
                  )}
                  <p className="mt-2 text-[12px] font-semibold text-text-muted">Commits in this sync</p>
                  <ul className="text-[12px] text-text-secondary">
                    {sync.commits.map((c) => (
                      <li key={c.sha}>
                        <code title={c.sha}>{shortSha(c.sha)}</code> {c.author}, {c.committedAt.slice(0, 10)}: {c.subject}
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ol>
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
